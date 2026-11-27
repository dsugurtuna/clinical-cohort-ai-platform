from __future__ import annotations

import logging
import os
import threading
import uuid
from collections import Counter, OrderedDict
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from vte_extractor import VTEExtractor

# --- Configuration ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_BATCH_SIZE = 500
MAX_STORED_BATCHES = 100

app = FastAPI(
    title="Phenotype NLP Service",
    description="Flags venous thromboembolism (VTE) mentions in free-text reports using rules and negation cues.",
    version="2.1.0",
)


# --- Models ---
class ClinicalNote(BaseModel):
    patient_id: str = Field(..., min_length=1, max_length=128)
    encounter_id: str = Field(..., min_length=1, max_length=128)
    text_content: str = Field(..., min_length=1, max_length=200_000)
    metadata: dict[str, Any] | None = None


class PhenotypeResponse(BaseModel):
    patient_id: str
    status: str
    has_vte: bool
    confidence: float
    evidence: list[str]


class BatchAcceptedResponse(BaseModel):
    message: str
    count: int
    batch_id: str


class BatchNoteResult(BaseModel):
    patient_id: str
    encounter_id: str
    status: str
    has_vte: bool
    confidence: float
    evidence: list[str]


class BatchStatusResponse(BaseModel):
    batch_id: str
    status: str
    count: int
    summary: dict[str, int]
    results: list[BatchNoteResult]


# --- Dependencies & Bounded In-Memory State ---
# One extractor per process. MODEL_PATH may name an installed spaCy package or a
# model directory; if it cannot be loaded the extractor falls back (see vte_extractor).
extractor = VTEExtractor(model_name=os.getenv("MODEL_PATH", "en_core_web_sm"))

_state_lock = threading.Lock()
_batch_store: OrderedDict[str, dict[str, Any]] = OrderedDict()
_metrics: dict[str, Any] = {
    "requests_total": 0,
    "batch_jobs_total": 0,
    "extractions_by_status": Counter(),
}


def _validate_note_non_blank(note: ClinicalNote) -> None:
    if not note.patient_id.strip():
        raise HTTPException(status_code=422, detail="patient_id must not be blank")
    if not note.encounter_id.strip():
        raise HTTPException(status_code=422, detail="encounter_id must not be blank")
    if not note.text_content.strip():
        raise HTTPException(status_code=422, detail="text_content must not be blank")


# --- Endpoints ---
@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "spacy_pipeline": extractor.model_name}


@app.get("/metrics", response_class=PlainTextResponse)
async def metrics() -> PlainTextResponse:
    with _state_lock:
        requests_total = _metrics["requests_total"]
        batch_jobs_total = _metrics["batch_jobs_total"]
        by_status = dict(_metrics["extractions_by_status"])

    lines = [
        "# HELP phenotype_nlp_requests_total Total extraction requests processed.",
        "# TYPE phenotype_nlp_requests_total counter",
        f"phenotype_nlp_requests_total {requests_total}",
        "# HELP phenotype_nlp_batch_jobs_total Total batch jobs accepted.",
        "# TYPE phenotype_nlp_batch_jobs_total counter",
        f"phenotype_nlp_batch_jobs_total {batch_jobs_total}",
        "# HELP phenotype_nlp_extractions_total Total clinical notes classified by status.",
        "# TYPE phenotype_nlp_extractions_total counter",
    ]
    for status_name in ("POSITIVE_VTE", "NEGATIVE_VTE", "NO_MENTION"):
        lines.append(f'phenotype_nlp_extractions_total{{status="{status_name}"}} {by_status.get(status_name, 0)}')

    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.post("/extract/vte", response_model=PhenotypeResponse)
async def extract_vte(note: ClinicalNote) -> PhenotypeResponse:
    """Analyse one clinical note for VTE mentions."""
    _validate_note_non_blank(note)
    # Log size only: identifiers and note text stay out of the logs.
    logger.info("Processing note (%d characters)", len(note.text_content))

    try:
        result = extractor.process_clinical_text(note.text_content)
    except (RuntimeError, ValueError, TypeError, LookupError, OSError) as exc:
        logger.error("Error processing note (%d characters)", len(note.text_content))
        raise HTTPException(status_code=500, detail="NLP Processing Failed") from exc

    with _state_lock:
        _metrics["requests_total"] += 1
        _metrics["extractions_by_status"][result["status"]] += 1

    return PhenotypeResponse(
        patient_id=note.patient_id,
        status=result["status"],
        has_vte=result["has_vte"],
        confidence=result["confidence_score"],
        evidence=result["extracted_terms"],
    )


@app.post("/batch/process", response_model=BatchAcceptedResponse)
async def batch_process(notes: list[ClinicalNote], background_tasks: BackgroundTasks) -> BatchAcceptedResponse:
    """Accept a bounded batch of notes, analyse them asynchronously, and retain summary results."""
    if not notes:
        raise HTTPException(status_code=422, detail="Batch must contain at least 1 note")
    if len(notes) > MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=422,
            detail=f"Batch exceeds maximum size of {MAX_BATCH_SIZE} notes",
        )
    for note in notes:
        _validate_note_non_blank(note)

    batch_id = uuid.uuid4().hex[:12]
    with _state_lock:
        _batch_store[batch_id] = {
            "batch_id": batch_id,
            "status": "queued",
            "count": len(notes),
            "summary": {},
            "results": [],
        }
        while len(_batch_store) > MAX_STORED_BATCHES:
            _batch_store.popitem(last=False)
        _metrics["batch_jobs_total"] += 1

    background_tasks.add_task(process_batch_job, notes, batch_id)
    return BatchAcceptedResponse(message="Batch received", count=len(notes), batch_id=batch_id)


@app.get("/batch/{batch_id}", response_model=BatchStatusResponse)
async def get_batch_status(batch_id: str) -> BatchStatusResponse:
    """Return status and classified outcomes (without raw note text) for a submitted batch."""
    with _state_lock:
        record = _batch_store.get(batch_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Batch not found")
        return BatchStatusResponse(**record)


def process_batch_job(notes: list[ClinicalNote], batch_id: str | None = None) -> Counter[str]:
    logger.info("Starting batch job for %d notes...", len(notes))
    raw_results = extractor.process_batch([note.text_content for note in notes])
    summary: Counter[str] = Counter(result["status"] for result in raw_results)

    note_results = [
        {
            "patient_id": note.patient_id,
            "encounter_id": note.encounter_id,
            "status": res["status"],
            "has_vte": res["status"] == "POSITIVE_VTE",
            "confidence": float(res.get("confidence", 0.0)),
            "evidence": list(res["terms"]),
        }
        for note, res in zip(notes, raw_results)
    ]

    with _state_lock:
        for status_name, count in summary.items():
            _metrics["extractions_by_status"][status_name] += count
        if batch_id is not None and batch_id in _batch_store:
            _batch_store[batch_id]["status"] = "completed"
            _batch_store[batch_id]["summary"] = dict(summary)
            _batch_store[batch_id]["results"] = note_results

    logger.info("Batch job finished: %s", dict(summary))
    return summary
