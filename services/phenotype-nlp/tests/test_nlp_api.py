"""HTTP-level tests for the phenotype-nlp FastAPI app."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SERVICE_DIR = Path(__file__).resolve().parent.parent
if str(SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICE_DIR))
_loaded_main = sys.modules.get("main")
if _loaded_main is not None and Path(getattr(_loaded_main, "__file__", "")).resolve().parent != SERVICE_DIR:
    sys.modules.pop("main", None)

# Use a lightweight tokenizer so HTTP tests never depend on a downloaded model.
os.environ.setdefault("MODEL_PATH", "blank:en")

import main


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(main.app)


def test_health_reports_loaded_pipeline(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["spacy_pipeline"] == main.extractor.model_name


def test_extract_vte_positive(client: TestClient) -> None:
    payload = {"patient_id": "test", "encounter_id": "e1", "text_content": "Patient has PE"}
    response = client.post("/extract/vte", json=payload)
    assert response.status_code == 200
    assert response.json() == {
        "patient_id": "test",
        "status": "POSITIVE_VTE",
        "has_vte": True,
        "confidence": 0.95,
        "evidence": ["PE"],
    }


def test_extract_vte_cross_sentence_positive(client: TestClient) -> None:
    payload = {"patient_id": "p1", "encounter_id": "e1", "text_content": "No fever. Acute PE."}
    response = client.post("/extract/vte", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "POSITIVE_VTE"
    assert body["has_vte"] is True
    assert body["evidence"] == ["PE"]


def test_extract_vte_negated(client: TestClient) -> None:
    payload = {"patient_id": "p2", "encounter_id": "e2", "text_content": "No evidence of DVT."}
    response = client.post("/extract/vte", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "NEGATIVE_VTE"
    assert body["has_vte"] is False
    assert body["evidence"] == []


def test_extract_vte_rejects_missing_and_blank_fields(client: TestClient) -> None:
    assert client.post("/extract/vte", json={"patient_id": "p3"}).status_code == 422
    assert (
        client.post(
            "/extract/vte",
            json={"patient_id": "   ", "encounter_id": "e1", "text_content": "Patient has PE"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/extract/vte",
            json={"patient_id": "p3", "encounter_id": "e1", "text_content": "   \n  "},
        ).status_code
        == 422
    )


def test_extract_vte_does_not_leak_phi_in_logs(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO")
    payload = {
        "patient_id": "SYNTH-SECRET-ID-999",
        "encounter_id": "ENC-SECRET-777",
        "text_content": "Sensitive clinical prose about PE.",
    }
    response = client.post("/extract/vte", json=payload)
    assert response.status_code == 200
    assert "SYNTH-SECRET-ID-999" not in caplog.text
    assert "ENC-SECRET-777" not in caplog.text
    assert "Sensitive clinical prose" not in caplog.text


def test_batch_process_accepts_and_stores_results(client: TestClient) -> None:
    notes = [
        {"patient_id": "a", "encounter_id": "1", "text_content": "Pulmonary embolism confirmed."},
        {"patient_id": "b", "encounter_id": "2", "text_content": "No thrombus seen."},
    ]
    response = client.post("/batch/process", json=notes)
    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Batch received"
    assert body["count"] == 2
    assert len(body["batch_id"]) == 12

    status_resp = client.get(f"/batch/{body['batch_id']}")
    assert status_resp.status_code == 200
    status_body = status_resp.json()
    assert status_body["status"] == "completed"
    assert status_body["count"] == 2
    assert status_body["summary"] == {"POSITIVE_VTE": 1, "NEGATIVE_VTE": 1}
    assert len(status_body["results"]) == 2
    assert "text_content" not in str(status_body)


def test_batch_process_rejects_empty_and_oversized_batches(client: TestClient) -> None:
    assert client.post("/batch/process", json=[]).status_code == 422
    oversized = [
        {"patient_id": f"p{i}", "encounter_id": "e1", "text_content": "No PE."} for i in range(main.MAX_BATCH_SIZE + 1)
    ]
    assert client.post("/batch/process", json=oversized).status_code == 422


def test_batch_unknown_id_returns_404(client: TestClient) -> None:
    assert client.get("/batch/nonexistent").status_code == 404


def test_batch_job_counts_statuses() -> None:
    notes = [
        main.ClinicalNote(patient_id="a", encounter_id="1", text_content="Pulmonary embolism confirmed."),
        main.ClinicalNote(patient_id="b", encounter_id="2", text_content="No thrombus seen."),
        main.ClinicalNote(patient_id="c", encounter_id="3", text_content="Headache."),
    ]
    summary = main.process_batch_job(notes)
    assert summary == {"POSITIVE_VTE": 1, "NEGATIVE_VTE": 1, "NO_MENTION": 1}


def test_metrics_endpoint_exposes_prometheus_counters(client: TestClient) -> None:
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "phenotype_nlp_requests_total" in response.text
    assert 'phenotype_nlp_extractions_total{status="POSITIVE_VTE"}' in response.text
