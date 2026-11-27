from __future__ import annotations

import logging
import os
import tempfile
import threading
from collections import Counter
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from sdc_check import check_disclosure_risk
from visual_pii_auditor import MAX_IMAGE_BYTES, VisualPIIAuditor

# --- Configuration ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

CHUNK_SIZE_BYTES = 64 * 1024
ALLOWED_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".pdf", ".tiff", ".tif", ".txt"})

app = FastAPI(
    title="Visual Governance Auditor",
    description="Visual inspection of redacted documents and statistical disclosure control checks. The VLM call is mocked.",
    version="1.1.0",
)

auditor = VisualPIIAuditor(model=os.getenv("VLM_MODEL"))

_metrics_lock = threading.Lock()
_metrics: dict[str, Any] = {
    "requests_total": 0,
    "sdc_checks_total": 0,
    "audits_by_outcome": Counter(),
}


class AuditResponse(BaseModel):
    filename: str
    is_safe: bool
    risk_score: float
    detected_issues: list[str]
    reasoning: str
    mocked: bool


class SDCRequest(BaseModel):
    records: list[dict[str, Any]]
    threshold: int = Field(default=5, ge=2, le=100)
    columns: list[str] | None = None


class SDCViolationResponse(BaseModel):
    columns: list[str]
    flagged_cells: int
    min_cell_count: int


class SDCResponse(BaseModel):
    is_safe: bool
    threshold: int
    row_count: int
    checked_columns: list[str]
    univariate_violations: list[SDCViolationResponse]
    crosstab_violations: list[SDCViolationResponse]


def _has_valid_magic_bytes(suffix: str, header: bytes) -> bool:
    if suffix == ".png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if suffix in {".jpg", ".jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if suffix == ".pdf":
        return header.startswith(b"%PDF-")
    if suffix in {".tif", ".tiff"}:
        return header.startswith((b"II*\x00", b"MM\x00*"))
    return suffix == ".txt"


@app.get("/health")
async def health_check() -> dict[str, Any]:
    return {"status": "healthy", "vlm_model": auditor.model_name, "vlm_mocked": auditor.MOCKED}


@app.get("/metrics", response_class=PlainTextResponse)
async def metrics() -> PlainTextResponse:
    with _metrics_lock:
        requests_total = _metrics["requests_total"]
        sdc_checks_total = _metrics["sdc_checks_total"]
        by_outcome = dict(_metrics["audits_by_outcome"])

    lines = [
        "# HELP governance_auditor_requests_total Total document audit requests processed.",
        "# TYPE governance_auditor_requests_total counter",
        f"governance_auditor_requests_total {requests_total}",
        "# HELP governance_auditor_sdc_checks_total Total statistical disclosure control checks processed.",
        "# TYPE governance_auditor_sdc_checks_total counter",
        f"governance_auditor_sdc_checks_total {sdc_checks_total}",
        "# HELP governance_auditor_audits_total Total visual audit outcomes.",
        "# TYPE governance_auditor_audits_total counter",
        f'governance_auditor_audits_total{{outcome="safe"}} {by_outcome.get("safe", 0)}',
        f'governance_auditor_audits_total{{outcome="unsafe"}} {by_outcome.get("unsafe", 0)}',
    ]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.post("/audit/document", response_model=AuditResponse)
async def audit_document(file: Annotated[UploadFile, File()]) -> AuditResponse:
    """Upload a redacted document page (max 10 MB) to be checked for visible PII."""
    raw_name = file.filename or "upload"
    safe_name = Path(raw_name).name or "upload"
    suffix = Path(safe_name).suffix.lower()[:10]
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail=f"Unsupported file type: {suffix or 'none'}")

    max_bytes = int(os.getenv("MAX_UPLOAD_BYTES", str(MAX_IMAGE_BYTES)))
    require_magic = os.getenv("REQUIRE_MAGIC_BYTES", "false").lower() == "true" or not auditor.MOCKED

    fd, temp_path = tempfile.mkstemp(suffix=suffix)
    total_bytes = 0
    header_bytes = b""

    try:
        with os.fdopen(fd, "wb") as buffer:
            while True:
                chunk = await file.read(CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                if total_bytes == 0:
                    header_bytes = chunk[:16]
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Uploaded file exceeds {max_bytes} byte limit",
                    )
                buffer.write(chunk)

        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")

        if require_magic and not _has_valid_magic_bytes(suffix, header_bytes):
            raise HTTPException(status_code=415, detail="File signature does not match extension")

        logger.info("Auditing uploaded file (%s, %d bytes)", suffix or "no extension", total_bytes)
        result = auditor.audit_document(temp_path)
    except HTTPException:
        raise
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        logger.error("Visual audit failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Visual Audit Failed") from exc
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)

    with _metrics_lock:
        _metrics["requests_total"] += 1
        outcome_label = "safe" if result.is_safe else "unsafe"
        _metrics["audits_by_outcome"][outcome_label] += 1

    return AuditResponse(
        filename=safe_name,
        is_safe=result.is_safe,
        risk_score=result.risk_score,
        detected_issues=result.detected_pii,
        reasoning=result.reasoning,
        mocked=auditor.MOCKED,
    )


@app.post("/audit/sdc", response_model=SDCResponse)
async def audit_statistical_disclosure(payload: SDCRequest) -> SDCResponse:
    """Run 1-way and 2-way small-cell disclosure checks on candidate tabular records."""
    if not payload.records or len(payload.records) > 10_000:
        raise HTTPException(
            status_code=422,
            detail="records must contain between 1 and 10000 items",
        )
    try:
        sdc_result = check_disclosure_risk(
            records=payload.records,
            threshold=payload.threshold,
            columns=payload.columns,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    with _metrics_lock:
        _metrics["sdc_checks_total"] += 1

    return SDCResponse(
        is_safe=sdc_result.is_safe,
        threshold=sdc_result.threshold,
        row_count=sdc_result.row_count,
        checked_columns=sdc_result.checked_columns,
        univariate_violations=[
            SDCViolationResponse(
                columns=v.columns,
                flagged_cells=v.flagged_cells,
                min_cell_count=v.min_cell_count,
            )
            for v in sdc_result.univariate_violations
        ],
        crosstab_violations=[
            SDCViolationResponse(
                columns=v.columns,
                flagged_cells=v.flagged_cells,
                min_cell_count=v.min_cell_count,
            )
            for v in sdc_result.crosstab_violations
        ],
    )
