# API reference

Every endpoint exposed by the four services, with responses verified against the service code and
tests. There is no authentication and no rate limiting yet. The two FastAPI services also serve
OpenAPI docs at `/docs` and schemas at `/openapi.json`.

Ports below match `docker-compose.ci.yml` (`make up`). Through the nginx gateway in
`docker-compose.yml` (`make up-all`), reach `http://localhost:8000` (or `http://localhost:3000/api/`
from the UI container).

## phenotype-nlp (port 8001)

### `GET /health`

```json
{"status":"healthy","spacy_pipeline":"en_core_web_sm"}
```

### `GET /metrics`

Prometheus text exposition counters (`phenotype_nlp_requests_total`, `phenotype_nlp_batch_jobs_total`,
and `phenotype_nlp_extractions_total{status=...}`).

### `POST /extract/vte`

Request:

```json
{
  "patient_id": "P001",
  "encounter_id": "E001",
  "text_content": "CT shows acute pulmonary embolism. No DVT.",
  "metadata": {}
}
```

Rejects missing or whitespace-only required fields with `422`.

Responses:

```json
{"patient_id":"P001","status":"POSITIVE_VTE","has_vte":true,"confidence":0.95,"evidence":["pulmonary embolism"]}
{"patient_id":"P002","status":"NEGATIVE_VTE","has_vte":false,"confidence":0.0,"evidence":[]}
{"patient_id":"P003","status":"NO_MENTION","has_vte":false,"confidence":0.0,"evidence":[]}
```

- `status` is one of `POSITIVE_VTE`, `NEGATIVE_VTE` (every mention negated in-sentence), or `NO_MENTION`.
- `evidence` deduplicates matched terms case-insensitively while preserving first-seen casing.
- `confidence` is a fixed `0.95` placeholder for positive findings (`0.0` otherwise), not a calibrated probability.

### `POST /batch/process` and `GET /batch/{batch_id}`

Accepts a JSON array of `1..500` notes (`ClinicalNote`). Empty or oversized arrays return `422`.

```json
{"message":"Batch received","count":2,"batch_id":"a1b2c3d4e5f6"}
```

`GET /batch/{batch_id}` returns batch status (`queued` or `completed`), per-status counts, and
per-note classification results (without storing raw `text_content`), bounded in memory to the
latest 100 batches. Unknown batch IDs return `404`.

## governance-auditor (port 8002)

### `GET /health`

```json
{"status":"healthy","vlm_model":"llava-v1.5-7b","vlm_mocked":true}
```

Reports the `VLM_MODEL` environment setting (`gpt-4-vision-preview` when unset).

### `GET /metrics`

Prometheus text exposition counters (`governance_auditor_requests_total`,
`governance_auditor_sdc_checks_total`, and `governance_auditor_audits_total{outcome=...}`).

### `POST /audit/document`

Multipart upload with field `file` (max 10 MB; allowed extensions: `.png`, `.jpg`, `.jpeg`, `.pdf`,
`.tiff`, `.tif`, `.txt`). Empty uploads return `400`, disallowed extensions or mismatched magic bytes
(when `REQUIRE_MAGIC_BYTES=true` or non-mocked) return `415`, and oversized uploads return `413`.

```bash
curl -s -X POST http://localhost:8002/audit/document -F "file=@page1.png"
```

```json
{"filename":"page1.png","is_safe":false,"risk_score":0.95,"detected_issues":["Patient Name: Sarah Jones","DOB: 12/05/1980"],"reasoning":"Found unredacted patient name in the top-left header and DOB in the footer. Redaction box on the diagnosis section is transparent.","mocked":true}
```

While `mocked` is `true`, `_call_vlm_api` returns the canned JSON response. Strict validation rejects
non-boolean `is_safe` strings (`"false"`), out-of-bounds risk scores, or empty reasoning and fails
closed (`is_safe: false`, `risk_score: 1.0`). Any non-empty `detected_issues` or `risk_score >= 0.5`
also forces `is_safe: false`.

### `POST /audit/sdc`

Runs 1-way univariate and 2-way pairwise cross-tabulation small-cell checks on candidate tabular
records (default `threshold: 5`).

```json
{
  "records": [{"site": "SITE_A", "arm": "T1"}],
  "threshold": 5
}
```

Returns `is_safe`, `checked_columns`, `univariate_violations`, and `crosstab_violations` without
echoing raw identifying cell values.

## clinical-ingestion (R, port 8000 inside container)

### `GET /health`

```json
{"status":["online"],"backend":["R 4.2.0"]}
```

### `POST /harmonize?input_file=<path>&trust_id=<code>`

`input_file` must resolve safely inside `CLINICAL_DATA_DIR` (default `/data/clinical`). `trust_id`
must be one of `SITE_A`, `SITE_B`, `SITE_C`, `SITE_D`.

Returns `400` for invalid `trust_id` or traversal paths, `404` when the file is missing, and `500`
on unexpected processing failures. Successful responses return `rows_processed` and the harmonised
`records` (flat table, not OMOP CDM).

## genomic-bridge (R, port 8000 inside container)

### `GET /health`

```json
{"status":["online"]}
```

### `GET /status/<patient_id>`

Mock endpoint reporting a synthetic linkage record:

```json
{"mocked":[true],"patient_id":["P001"],"has_linkage":[true],"partner_sample_id":["EXT_SAMPLE_P001"]}
```

### `POST /link-cohort?cohort_file=<path>`

Validates `cohort_file` inside `GENOMIC_DATA_DIR`, joins against `LINKAGE_BRIDGE_FILE` and
`GENOMIC_MANIFEST_FILE`, checks `HPC_DATA_DIR` file availability, and writes QC-filtered exports to
`GENOMIC_EXPORT_DIR`. Returns `400` on path traversal, `404` on missing input files, and `500` on
duplicate keys or schema errors.
