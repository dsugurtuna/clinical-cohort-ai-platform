"""HTTP-level tests for the governance-auditor FastAPI app."""

from __future__ import annotations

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

import main


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(main.app)


def test_health_says_the_model_call_is_mocked(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "vlm_model": main.auditor.model_name, "vlm_mocked": True}


def test_audit_document_returns_canned_mock_result(client: TestClient) -> None:
    files = {"file": ("page1.png", b"not really an image", "image/png")}
    response = client.post("/audit/document", files=files)
    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "page1.png"
    assert body["is_safe"] is False
    assert body["risk_score"] == 0.95
    assert len(body["detected_issues"]) == 2
    assert body["mocked"] is True


def test_upload_filename_is_not_used_as_a_path(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, str] = {}

    def fake_audit(path: str) -> object:
        seen["path"] = path
        return main.auditor._parse_vlm_response({})

    monkeypatch.setattr(main.auditor, "audit_document", fake_audit)
    files = {"file": ("../../etc/evil.png", b"x", "image/png")}
    response = client.post("/audit/document", files=files)
    assert response.status_code == 200
    assert "etc/evil" not in seen["path"]
    assert seen["path"].endswith(".png")
    assert response.json()["filename"] == "evil.png"


def test_parser_failure_fails_closed(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main.auditor, "_call_vlm_api", lambda image, prompt: {"unexpected": "shape"})
    files = {"file": ("page2.png", b"x", "image/png")}
    body = client.post("/audit/document", files=files).json()
    assert body["is_safe"] is False
    assert body["risk_score"] == 1.0


def test_rejects_empty_file(client: TestClient) -> None:
    files = {"file": ("empty.png", b"", "image/png")}
    response = client.post("/audit/document", files=files)
    assert response.status_code == 400


def test_rejects_disallowed_extension(client: TestClient) -> None:
    files = {"file": ("payload.sh", b"#!/bin/sh\nexit 0\n", "text/x-shellscript")}
    response = client.post("/audit/document", files=files)
    assert response.status_code == 415


def test_rejects_oversized_upload(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "16")
    files = {"file": ("large.png", b"x" * 32, "image/png")}
    response = client.post("/audit/document", files=files)
    assert response.status_code == 413


def test_strict_magic_bytes_validation(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REQUIRE_MAGIC_BYTES", "true")
    bad = client.post("/audit/document", files={"file": ("spoof.png", b"not-a-png", "image/png")})
    assert bad.status_code == 415

    good = client.post(
        "/audit/document",
        files={"file": ("valid.png", b"\x89PNG\r\n\x1a\ncontent", "image/png")},
    )
    assert good.status_code == 200


def test_sdc_endpoint_flags_small_cells(client: TestClient) -> None:
    records = [{"site": "SITE_A", "arm": "T1"} for _ in range(5)] + [{"site": "SITE_B", "arm": "T2"}]
    resp = client.post("/audit/sdc", json={"records": records, "threshold": 5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_safe"] is False
    assert len(body["univariate_violations"]) == 2


def test_metrics_endpoint_exposes_prometheus_counters(client: TestClient) -> None:
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "governance_auditor_requests_total" in resp.text
    assert "governance_auditor_sdc_checks_total" in resp.text
