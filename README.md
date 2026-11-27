# Clinical Cohort AI Platform

[![CI/CD Pipeline](https://github.com/dsugurtuna/clinical-cohort-ai-platform/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/dsugurtuna/clinical-cohort-ai-platform/actions/workflows/ci.yml)
[![Licence: Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue.svg)](LICENSE)

> **Note:** Independent open-source reference architecture on synthetic data; unaffiliated with any clinical study, health data hub, or employer. Kubernetes and Terraform definitions are architectural reference specs only (design-level; never deployed or applied).

A reference implementation of a small clinical research data platform: four services that flag
clinical events in free text, audit redacted documents and tabular outputs for disclosure risk,
standardise prescribing extracts, and link a clinical cohort to synthetic genomic sample IDs. Some
parts work end to end; others are scaffolds with mocked external calls. The table under
[What works today](#what-works-today) says which is which.

## The problem

Research on chronic inflammatory conditions needs three kinds of data that usually live apart:

- clinical records from several hospital sites, each with its own column names, date formats and drug
  spellings;
- free-text reports (radiology, discharge letters) where important events, such as a venous
  thromboembolism (VTE), are written down but rarely coded;
- genomic data on a separate high-performance computing (HPC) system, which may only be joined to
  clinical data through a pseudonymised ID bridge.

Before anything leaves the secure environment, someone also has to check outputs for small counts
and redaction failures. Doing each step by hand is slow and hard to repeat.

## What this does

Each step is a separate service with its own tests.

| Service | Language | What it does |
|---|---|---|
| `phenotype-nlp` | Python, FastAPI, spaCy | Flags VTE mentions in a report, ignores sentence-scoped negated ones (`"no evidence of PE"`), and exposes `/extract/vte`, `/batch/process`, `/batch/{batch_id}`, and `/metrics`. |
| `governance-auditor` | Python, FastAPI | Validates uploaded redacted pages (`10 MB` cap, extension/magic checks), runs fail-closed VLM response parsing (**model call mocked**), checks 1-way and 2-way small-cell disclosure risk at `/audit/sdc`, and exposes `/metrics`. |
| `clinical-ingestion` | R, plumber | Reads one prescribing extract (Excel) inside `CLINICAL_DATA_DIR`, asserts required columns, standardises unambiguous UK/ISO dates and four biologic drug names, and returns QC-filtered flat rows. |
| `genomic-bridge` | R, plumber | Validates unique keys, joins a clinical cohort to an ID bridge and sample manifest, checks `HPC_DATA_DIR` file availability, and writes QC-filtered exports under `GENOMIC_EXPORT_DIR`. |

Around them: an nginx gateway config, a React dashboard shell, design-level Kubernetes manifests,
design-level Terraform for AWS, and a GitHub Actions pipeline.

### What works today

| Part | Status |
|---|---|
| VTE extraction (`phenotype-nlp`) | Works. Rule-based: 9 terms, whole-word negation cues within 6 non-whitespace tokens in the same sentence/clause (stops at `.`, `!`, `?`, `;`, or blank lines, with whitespace normalisation across line wraps). Evaluated on a 50-note synthetic benchmark (`eval_vte.py`: Precision `0.9259`, Recall `1.0`, F1 `0.9615`; 2 documented false positives on post-term/hedge phrasing). Not evaluated on real hospital notes; `confidence` is a fixed `0.95` placeholder. |
| Tokenizer / SciSpacy | Configurable via `MODEL_PATH` (default `en_core_web_sm` in Docker/Compose). Falls back cleanly to `blank:en` or a built-in pure-Python regex tokenizer (`builtin:regex`) when spaCy is absent. |
| Visual PII audit (`governance-auditor`) | Reference implementation with a mocked model call (`MOCKED = True`). Enforces upload size/extension guards, base64 file encoding, strict boolean/numeric schema validation (`"false"` fails closed), and `VLM_MODEL` configuration. `_call_vlm_api` returns the same canned answer for every file. |
| Statistical disclosure control (`/audit/sdc` & `disclosure_control_check.R`) | Checks 1-way univariate and 2-way pairwise cross-tabulations for non-zero cell counts below `threshold` (default `5`). Python endpoint is tested in `pytest`; standalone R helper aligns with the same 1-way + 2-way logic. |
| Prescribing harmonisation (`clinical-ingestion`) | Validates required columns, unambiguous UK/ISO dates (rejects `mdy` mixing), and synthetic site codes `SITE_A..SITE_D`, with path-traversal guards and proper HTTP `400`/`404`/`500` error codes. Output is a flat table, **not** the OMOP Common Data Model. |
| Genomic linkage (`genomic-bridge`) | Enforces unique `patient_id` and `partner_sample_id` keys, zero-row guards, `HPC_DATA_DIR` (default `/var/data/synthetic`), and writes exports under `GENOMIC_EXPORT_DIR`. `GET /status/{id}` remains a mock (`EXT_SAMPLE_<id>`). `vcf_slicer.sh` validates inputs, passes `--no-version`, and strips `##bcftools_` headers (untested against live `bcftools` in CI). |
| Dashboard (`ui/`) | Builds in CI (`tsc` + `vite build`). Static illustrative charts (`Cohort Cases`, `COHORT-CLIN-DEMO-01`) and three placeholder pages. Non-root Nginx proxies `/api/*` to `api-gateway:80`. |
| Postgres and Redis | Started by Docker Compose (`127.0.0.1`-bound Redis with dev auth placeholder). No service reads/writes Postgres or Redis yet. |
| Kubernetes (`infrastructure/k8s/base`) | **Architectural reference spec (never deployed).** Includes `ServiceAccount`, `PersistentVolumeClaim`s, all 4 service Deployments/Services, Ingress path rewrites (`:8000`/`:8001`/`:8002`), DNS (`53`) and DB (`5432`) egress NetworkPolicies, non-root `securityContext`, and `:main` image tags. Secrets (`database-credentials`, `vlm-credentials`) are expected out-of-band. |
| Terraform (`infrastructure/terraform/aws`) | **Architectural reference spec (never planned or applied).** VPC with flow logs, EKS `1.31` (private-first API, KMS secret envelope encryption, CPU-only node group), RDS PostgreSQL `15.8` (`log_statement = "ddl"`), and encrypted ElastiCache Redis replication group (at-rest KMS + TLS + AUTH token). |
| Authentication | None between services. Do not expose endpoints to untrusted networks. |

The repository contains no patient data. Tests, benchmarks, and examples use invented synthetic sentences and IDs (`P001`, `SITE_A`, `EXT_SAMPLE_001`, `SYN-001`).

## Quickstart

These commands run offline with no API keys and no Docker:

```bash
git clone https://github.com/dsugurtuna/clinical-cohort-ai-platform.git
cd clinical-cohort-ai-platform
make test     # Python (pytest) and R (testthat) unit tests
make lint     # ruff lint and format check
make ui       # needs Node.js 22: type-check and build the dashboard
```

To run the synthetic VTE evaluation benchmark (`50` curated synthetic clinical notes):

```bash
python services/phenotype-nlp/eval_vte.py --model builtin:regex
```

To run the two Python services locally with Docker Compose (as tested in CI):

```bash
make up
curl -s http://localhost:8001/health
curl -s -X POST http://localhost:8001/extract/vte \
  -H "Content-Type: application/json" \
  -d '{"patient_id": "P001", "encounter_id": "E001", "text_content": "CT shows acute pulmonary embolism. No DVT."}'
make down
```

The second call returns:

```json
{"patient_id":"P001","status":"POSITIVE_VTE","has_vte":true,"confidence":0.95,"evidence":["pulmonary embolism"]}
```

`make up-all` starts every container, including the R services, gateway, and non-root UI dashboard.

## How it works

```mermaid
flowchart LR
    UI["Dashboard (React)<br/>illustrative data only"] -.->|/api proxy| GW
    GW["nginx gateway :80"] --> NLP["phenotype-nlp :8001<br/>PhraseMatcher + sentence-scoped negation"]
    GW --> AUD["governance-auditor :8002<br/>upload guards, mocked VLM, 1/2-way SDC"]
    GW --> ING["clinical-ingestion :8000<br/>R / plumber"]
    GW --> BRG["genomic-bridge :8000<br/>R / plumber"]
    ING -.->|cohort file| BRG
    BRG -.->|sample list| VCF["vcf_slicer.sh<br/>bcftools, synthetic/HPC side"]
    PG[("Postgres<br/>unused so far")]
```

1. **Harmonise.** `process_trust_prescribing()` reads an extract inside `CLINICAL_DATA_DIR`, asserts
   required columns, maps drug names such as `"Humira Pen"` to `"Adalimumab"`, parses unambiguous
   UK/ISO dates, and keeps rows with a valid date and target drug.
2. **Extract phenotypes.** `VTEExtractor` matches 9 VTE terms case-insensitively, deduplicates by
   lowercase surface form, and drops mentions negated within 6 non-whitespace tokens inside the
   current sentence/clause.
3. **Link.** `link_cohort()` enforces unique `patient_id` keys and inner-joins the cohort to the
   bridge table; `select_exportable()` keeps samples with `qc_status == "PASS"`, contamination below
   `0.05`, and at least one file under `HPC_DATA_DIR`.
4. **Check outputs.** `governance-auditor` runs mocked fail-closed visual PII checks (`/audit/document`)
   and 1-way + 2-way small-cell statistical disclosure checks (`/audit/sdc`).

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/API.md](docs/API.md),
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md), and the reasoning behind each choice in
[docs/WHY.md](docs/WHY.md).

## Limitations and what this is not

- It is not deployed anywhere and has never processed real patient data.
- Kubernetes and Terraform definitions are architectural design specs only.
- It is not an OMOP CDM pipeline, and it does not certify compliance with any regulatory framework.
- The VTE synthetic benchmark (`50` synthetic notes) shows known false-positive limits on post-term
  negations (`"PE unlikely"`) and clinical hedges (`"cannot exclude DVT"`).
- The visual PII check returns a mocked canned result until a real VLM backend is connected.
- No service-to-service authentication or internal mTLS is implemented yet.

## Licence

Apache License 2.0. See [LICENSE](LICENSE).

---

Personal project by [Ugur Tuna](https://github.com/dsugurtuna). Not affiliated with or endorsed by
any employer.
