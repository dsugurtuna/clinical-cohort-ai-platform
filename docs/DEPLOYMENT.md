# Deployment guide

What runs locally, what CI checks, and what remains architectural design only. Nothing in this
repository has been deployed to a shared or production environment.

## Local, without Docker

Needs Python 3.10+ (3.11 in Docker/CI), R (with `testthat`, `dplyr`, `tibble`, `stringr`,
`checkmate`, `data.table`), and Node.js 22.

```bash
make test          # pytest for both Python services, testthat for both R services
make eval-nlp      # run the 50-note synthetic VTE evaluation benchmark
make lint          # ruff lint & format check
make typecheck     # mypy across both Python services
make ui            # npm ci + tsc + vite build
make k8s-validate  # needs kubectl and kubeconform on PATH
```

## Docker Compose

| Command | Starts | Tested by CI |
|---|---|---|
| `make up` (`docker-compose.ci.yml`) | `phenotype-nlp`, `governance-auditor`, `postgres` | Yes |
| `make up-all` (`docker-compose.yml`) | All 4 services, non-root `dashboard`, `api-gateway`, `postgres`, `redis` | No |

`docker-compose.yml` mounts `./data/clinical` to `/data/clinical` (`clinical-ingestion`) and
`${HPC_DATA_DIR:-./data/synthetic}` to `/var/data/synthetic` (`genomic-bridge`), both read-only.
Compose files use local dev-only credential defaults (`${POSTGRES_PASSWORD:-dev_only_postgres_password}`,
`${REDIS_PASSWORD:-dev_only_redis_password}`); never reuse dev defaults outside localhost.

## CI/CD (`.github/workflows/ci.yml`)

CI validates linting (`ruff`), Python unit tests (`pytest`), R unit tests (`testthat`), UI build
(`tsc` + `vite build`), K8s manifest schema checks (`kubectl kustomize | kubeconform`), and live
Docker Compose integration calls against `phenotype-nlp` and `governance-auditor`. Recommended CI
hardening patches (pinned Trivy/Snyk, `mypy`, `npm run lint`, `terraform validate`, and R container
smoke tests) are tracked separately outside the workflow file.

## Kubernetes (`infrastructure/k8s/base` — Design Spec)

A self-contained Kustomize base defining `Namespace`, `ServiceAccount` (`clinical-cohort-sa`,
`automountServiceAccountToken: false`), `PersistentVolumeClaim`s (`nlp-model-pvc`,
`audit-logs-pvc`), `ConfigMap`, Deployments/Services/HPAs for all four services (non-root UID
`1000`, `readOnlyRootFilesystem: true`, `ALL` capabilities dropped), Ingress with nginx regex
path rewriting (`/api/v1/{nlp,audit,clinical,genomic}`), and NetworkPolicies (`default-deny-all`,
ingress from `ingress-nginx`, DNS UDP/TCP `53` egress to `kube-system`, and service egress to
Postgres `5432` / Redis `6379`).

Before deploying to a real cluster:

- provision Secrets `database-credentials` and `vlm-credentials` via External Secrets Operator or
  AWS Secrets Manager CSI Driver (no secret literals are committed in `kustomization.yaml`);
- replace the placeholder Ingress host `api.clinical-cohort.example.org` and pin immutable image
  digests instead of `:main`;
- add environment overlays (`overlays/staging`, `overlays/production`) and real database/Redis
  manifests or managed endpoints.

## Terraform (`infrastructure/terraform/aws` — Design Spec)

Architectural AWS specification for a Trusted Research Environment (TRE) — never planned or applied:

- VPC across 3 AZs with Flow Logs and isolated database subnets;
- EKS `1.31` with private-first API (`eks_public_access_enabled = false` by default, `0.0.0.0/0`
  rejected via variable validation), KMS envelope encryption for Kubernetes Secrets, and a CPU-only
  managed node group;
- RDS PostgreSQL `15.8` with KMS storage encryption and `log_statement = "ddl"` (preventing query
  literals and patient fields from entering database logs);
- ElastiCache Redis replication group (`aws_elasticache_replication_group`) with KMS encryption at
  rest, TLS in transit, and sensitive `redis_auth_token` variable validation.
