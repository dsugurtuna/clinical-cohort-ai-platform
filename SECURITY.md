# Security policy

This is a personal reference implementation. It is not deployed anywhere and has never handled
real patient data. Fixes go to `main`; there are no maintained release branches.

## Reporting a vulnerability

Please do not put details of a vulnerability in a public issue.

- If the repository's **Security** tab offers **Report a vulnerability**, use it.
- Otherwise, open an issue that only asks for a private contact, and the details can follow there.

Never include real patient or participant data in a report, an issue or a pull request.

## Known security limitations

These are known scope boundaries in this reference implementation:

- No endpoint authenticates or authorises callers, and there is no mTLS between containers.
- `clinical-ingestion` `POST /harmonize` and `genomic-bridge` `POST /link-cohort` read CSV/Excel
  files inside configured server directories (`CLINICAL_DATA_DIR`, `GENOMIC_DATA_DIR`) with path
  traversal checks; do not expose them without authentication.
- Local `docker-compose*.yml` files provide dev-only fallback credentials for Postgres/Redis and
  are not intended for production deployment.
- Kubernetes and Terraform configurations are design-level reference specs that have never been
  deployed to a live cluster or AWS account.
- While `.github/workflows/ci.yml` currently runs Trivy/Snyk in non-blocking mode, recommended CI
  hardening patches are tracked separately.

## Implemented security controls

- **Non-root containers:** All four service Dockerfiles and the UI Nginx container run as non-root
  users (`UID 1000` / `nginx`) with `readOnlyRootFilesystem: true` and `capabilities: drop: [ALL]`
  in the Kubernetes manifests.
- **Upload & type safety (`governance-auditor`):** Enforces a 10 MB upload cap, rejects empty files
  and disallowed extensions, validates JSON boolean/numeric types strictly, and fails closed
  (`is_safe = False`) on malformed VLM replies or non-empty PII findings.
- **Path & shell input safety:** R services reject `..` traversal and paths outside configured base
  directories; `vcf_slicer.sh` strictly validates `DAA_ID` and `REGION` regexes and strips
  `--no-version` / `##bcftools_` command headers.
- **PII-free logging:** Services log byte counts, character lengths, and aggregate status summaries
  only — never patient IDs, note prose, or client filenames.
- **TRE IaC hardening (design spec):** Terraform targets EKS `1.31` with private-first API access,
  KMS envelope encryption for Secrets, RDS `log_statement = "ddl"`, and TLS/KMS-encrypted Redis.
