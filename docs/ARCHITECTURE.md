# System architecture

This page describes what is in the repository today. Infrastructure specs in `infrastructure/k8s`
and `infrastructure/terraform` are architectural design references and have not been deployed. For
the reasoning behind each choice, see [WHY.md](WHY.md).

## Overview

The platform is split into four services, one per processing step, plus supporting pieces.

```mermaid
flowchart TB
    subgraph clinical["Secure clinical environment"]
        ING["clinical-ingestion (R, plumber)<br/>trust_data_harmonizer.R + harmonizer_rules.R"]
        NLP["phenotype-nlp (Python, FastAPI)<br/>vte_extractor.py + eval_vte.py"]
        AUD["governance-auditor (Python, FastAPI)<br/>visual_pii_auditor.py (mocked VLM) + sdc_check.py"]
    end
    subgraph genomic["Genomic environment"]
        BRG["genomic-bridge (R, plumber)<br/>linkage_manager.R + linkage_rules.R"]
        VCF["vcf_slicer.sh (bcftools)"]
    end
    ING -.->|cohort CSV| BRG
    BRG -.->|sample list file| VCF
    GW["nginx gateway :80"] --> NLP & AUD & ING & BRG
    UI["React dashboard<br/>illustrative static data"] -.->|/api proxy| GW
```

Dotted arrows represent file hand-offs or local browser calls. No service calls another over HTTP,
and nothing reads from or writes to Postgres or Redis yet.

## Components

### phenotype-nlp

- `vte_extractor.py`: `VTEExtractor` runs a case-insensitive phrase matcher over nine VTE terms.
  Mentions are negated if a cue (`"no"`, `"not"`, `"negative for"`, `"free of"`, `"ruled out"`,
  `"absence of"`, `"no evidence of"`, `"unlikely"`, `"doubtful"`) appears as a whole word within 6
  non-whitespace tokens before the span inside the same sentence/clause (stopping at `.`, `!`, `?`,
  `;`, or blank lines, and normalising wrapped whitespace). Matched evidence is deduplicated
  case-insensitively while preserving first-seen casing.
- Pipeline loading tries `MODEL_PATH` (default `en_core_web_sm`), then `blank:en`, and falls back
  to a pure-Python regex tokenizer (`builtin:regex`) when spaCy is not installed.
- `eval_vte.py`: reproducible synthetic benchmark over 50 curated synthetic clinical notes.
- `main.py`: FastAPI app exposing `/health`, `/metrics`, `/extract/vte`, `/batch/process` (bounded
  to 500 notes), and `/batch/{batch_id}` (bounded in-memory lookup of up to 100 recent batches).

### governance-auditor

- `visual_pii_auditor.py`: builds the audit prompt, reads and base64-encodes existing artifacts up
  to 10 MB, simulates a VLM call (`MOCKED = True`), and enforces strict type checks (`AuditResult`
  rejects `"false"` string coercions and forces `is_safe = False` whenever `detected_pii` is
  non-empty or `risk_score >= 0.5`). Logs record extensions and byte sizes without client paths.
- `sdc_check.py` (and companion `disclosure_control_check.R`): checks both 1-way univariate counts
  and 2-way pairwise cross-tabulations for non-zero cells below `threshold` (default `5`).
- `main.py`: FastAPI app exposing `/health` (wired to `VLM_MODEL`), `/metrics`, `/audit/document`,
  and `/audit/sdc`.

### clinical-ingestion

- `harmonizer_rules.R`: `standardise_drug()` (four biologic drug regex rules),
  `normalise_column_names()`, `validate_prescribing_columns()`, `parse_uk_iso_dates()`
  (unambiguous UK/ISO dates without `mdy` mixing), `harmonise_prescribing_df()`,
  `resolve_safe_clinical_path()`, and `VALID_TRUST_IDS` (`SITE_A..SITE_D`).
- `trust_data_harmonizer.R`: reads an Excel extract and applies `harmonise_prescribing_df()`.
  Output is a flat table (`trust_id, patient_id, drug_name_std, start_date, dose, frequency`), not
  OMOP CDM.
- `start_api.R`: plumber routes `/health` and `POST /harmonize` (path-guarded inside
  `CLINICAL_DATA_DIR`, returning `400`/`404`/`500` HTTP codes and harmonised rows).

### genomic-bridge

- `linkage_rules.R`: `link_cohort()` enforces unique `patient_id` keys before inner-joining the
  clinical cohort to the pseudonymised `partner_sample_id` bridge; `select_exportable()` filters
  for `qc_status == "PASS"`, strict `contamination_rate < 0.05`, and available WES/SNP files;
  `link_and_filter_export()` guards zero-row cohorts and checks `HPC_DATA_DIR` (default
  `/var/data/synthetic`).
- `linkage_manager.R`: reads CSVs via `data.table::fread()` and delegates to `link_and_filter_export()`.
- `start_linkage_service.R`: plumber routes `/health`, `/status/<patient_id>` (mock returning
  `EXT_SAMPLE_<id>`), and `POST /link-cohort` (path-guarded, writing CSV exports to `GENOMIC_EXPORT_DIR`).
- `vcf_slicer.sh`: strictly validates `DAA_ID` and `REGION`, runs `bcftools view --no-version` and
  `bcftools annotate --no-version`, strips `##bcftools_` headers, and indexes with `bgzip`/`tabix`.

### Supporting pieces

| Piece | Where | Notes |
|---|---|---|
| Gateway | `infrastructure/nginx/nginx.conf` | Routes `/extract/`, `/batch/`, `/health` -> `phenotype-nlp:8001`; `/audit/` -> `governance-auditor:8002`; `/ingest/` -> `clinical-ingestion:8000`; `/linkage/` -> `genomic-bridge:8000`. |
| Dashboard | `ui/` | React, Vite, Tailwind, served by non-root Nginx on port `3000`. `/api/` proxies to `api-gateway:80`. Illustrative static charts (`Cohort Cases`, `COHORT-CLIN-DEMO-01`). |
| Postgres, Redis | `docker-compose.yml` | Local dev placeholders (`127.0.0.1` Redis with dev auth token). Not yet wired to services. |
| Kubernetes (design) | `infrastructure/k8s/base` | Self-contained architectural manifests (`Namespace`, `ServiceAccount`, PVCs, 4 Deployments/Services, Ingress with rewrite rules, DNS/DB NetworkPolicies). Never deployed. |
| Terraform (design) | `infrastructure/terraform/aws` | Hardened TRE architectural spec (EKS `1.31`, KMS secret encryption, private-first endpoint, RDS `log_statement = "ddl"`, encrypted Redis replication group). Never planned or applied. |

## Ports

| Container | Port inside | Published by `docker-compose.yml` | Published by `docker-compose.ci.yml` |
|---|---|---|---|
| phenotype-nlp | 8001 | no (via gateway) | 8001 |
| governance-auditor | 8002 | no (via gateway) | 8002 |
| clinical-ingestion | 8000 | no (via gateway) | not started |
| genomic-bridge | 8000 | no (via gateway) | not started |
| api-gateway | 80 | 8000 | not started |
| dashboard | 3000 | 3000 | not started |
| postgres | 5432 | no | no |
| redis | 6379 | 127.0.0.1:6379 | not started |

## Designed but not built

Out of scope for this reference implementation:

- authentication (Keycloak, JWT) and mutual TLS between services;
- persistent database tables in Postgres or Redis queueing;
- Slurm / HPC job scheduler submission;
- live vision-language model API integration (`MOCKED = True`);
- OMOP CDM concept vocabulary mapping;
- a Helm chart.
