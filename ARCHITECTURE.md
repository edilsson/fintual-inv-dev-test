# Production Architecture

How to offer the portfolio optimization service as a scalable, reliable product for clients and internal teams.

**Implemented vs proposed.** What is deployed today is the Question 1 service: one stateless container running on Render, with CI on GitHub Actions. Everything else in this document (gateway, queue and workers, database, monitoring) is the production proposal. Production would run **the same container image** with these layers added around it, without rewriting the service.

## 1. Design principles

1. **What drives load, and what's at stake.** The optimizer produces *target weights*. It doesn't move money. Compute load comes from **how many** optimizations run and **how large** they are, not from assets under management. The money at stake drives a different set of requirements: **correctness, auditability and safe change management.** The design handles the two separately.
2. **A stateless compute core.** The optimization service holds no state. It scales by adding instances, and any instance can serve any request.
3. **Separate the optimizer from execution.** The optimizer produces a *proposal*. A separate rebalancing step applies business guardrails before any order exists.
4. **Managed services first.** A small team should spend its time on portfolio logic, not on running infrastructure.

## 2. Overview

```mermaid
flowchart LR
    subgraph Clients
        WEB[Web app / internal dashboard]
        API_CLIENTS[API clients / internal services]
    end

    subgraph Edge
        GW[API Gateway<br/>auth · rate limits · quotas]
    end

    subgraph Compute["Compute (Cloud Run)"]
        SYNC[Optimization API<br/>sync solves · job submission]
        WORKER[Optimization workers<br/>async, large / batch]
    end

    subgraph Async
        Q[Pub/Sub or Cloud Tasks<br/>job queue]
    end

    subgraph Data
        MD[Market data ingestion<br/>scheduled job]
        EST[(Estimates cache<br/>Memorystore / GCS)]
        DB[(Cloud SQL Postgres<br/>jobs · results · audit)]
        GCS[(GCS<br/>input snapshots)]
    end

    subgraph Downstream
        REB[Rebalancing service<br/>guardrails · approvals]
        OMS[Order execution]
    end

    WEB --> GW
    API_CLIENTS --> GW
    GW --> SYNC
    SYNC -->|POST /v1/jobs: enqueue| Q
    Q --> WORKER
    MD --> GCS
    MD --> EST
    SYNC --> EST
    WORKER --> EST
    SYNC --> DB
    WORKER --> DB
    DB --> REB
    REB --> OMS
```

## 3. Components

| Component | Technology | Responsibility | Why |
|---|---|---|---|
| **API Gateway** | Google API Gateway or Cloud Endpoints (Apigee at larger scale) | API keys / OAuth2, per-client rate limits and quotas, request size limits | Keeps auth and abuse protection out of the application code; quotas are per client. |
| **Optimization API (sync)** | FastAPI container on **Cloud Run** | Small requests (tens to hundreds of assets, sub-second solve). This is the Question 1 service, with the same image. | Autoscales on request load, scales to zero, revision-based rollouts, no cluster to manage. |
| **Optimization workers (async)** | Same image on Cloud Run (service or Jobs), triggered by **Pub/Sub / Cloud Tasks** | Large universes, batch runs such as "rebalance every model portfolio at close" | The queue absorbs bursts. Workers drain it at a controlled rate with retries and dead-lettering. HTTP connections never wait on long solves. |
| **Job API** | Endpoints on the Optimization API: `POST /v1/jobs` → `202 {job_id}`; `GET /v1/jobs/{id}` | Asynchronous contract, with idempotency keys | A client retry never creates a duplicate run. |
| **Market data ingestion** | Cloud Scheduler + Cloud Run Job | Pull prices daily from a market-data vendor, compute returns, run data-quality checks, store snapshots | Production clients shouldn't need to upload CSVs. The upload endpoint stays for research and ad-hoc use. |
| **Estimates cache** | Memorystore (Redis) or GCS | Precomputed daily covariance and expected returns per universe | Estimation is shared across requests. Results are deterministic, so they can be cached by `hash(data, params, model_version)`. |
| **Results and audit store** | **Cloud SQL (Postgres)** + GCS for input snapshots | Jobs, results, and an immutable audit record: inputs (by hash), parameters, `model_version`, weights, timestamps | In a regulated business you must be able to explain why a portfolio had certain weights on a given date. Postgres gives relational queries and transactions; GCS holds large inputs cheaply. |
| **Rebalancing service** | Separate service (outside this scope) | Turns target weights into trades, applying turnover limits, sanity bounds, and human approval above thresholds | A bug in the optimizer can never place orders directly. |
| **Frontend (optional)** | Next.js on Cloud Run or Firebase Hosting | Internal dashboard: run scenarios, compare portfolios, view history | Useful for the investment team. Not on the client's critical path. |

## 4. Request flows

**Sync (default for small problems):** Client → Gateway (auth, quota) → Optimization API → load cached estimates or compute them → solve → invariant checks → write the audit record → respond. Latency is dominated by the network. The solve takes milliseconds for about 12 assets.

**Async (large or batch):** Client → `POST /v1/jobs` with an idempotency key → row in Postgres (`queued`) → message on the queue → worker solves, checks invariants and stores the result (`done` or `failed`) → client polls `GET /v1/jobs/{id}` or receives a webhook. Failed messages are retried with backoff, then sent to a dead-letter topic that triggers an alert.

## 5. Scalability

| Load dimension | Approach |
|---|---|
| More requests | Stateless containers; Cloud Run autoscaling on concurrency. Throughput grows roughly linearly with instances. |
| Larger universes | Covariance grows as O(n²) and solve time faster than that. Up to a few hundred assets, sync is fine. Beyond that, use **factor-model covariance** (n×k instead of n×n) and the async path. |
| Batch bursts | Queue fan-out across autoscaled workers. The queue's maximum dispatch rate protects downstream systems. |
| Repeated work | Estimates cache and deterministic result cache. |
| Database | Writes happen once per optimization, which is modest volume. Add read replicas if dashboards grow. |

**Why not Kubernetes from day one?** Cloud Run already provides autoscaling, rollouts and isolation for a stateless HTTP container, with no cluster to operate. GKE becomes worth it with GPUs, long-running stateful workloads, or many services that need a shared service mesh. The container image moves to GKE unchanged if that day comes.

**Why GCP?** No strong reason. The design needs a category of services, not one provider, and the best choice is the cloud the team already runs on. Every component has a direct AWS equivalent:

| Component | GCP | AWS |
|---|---|---|
| Containers | Cloud Run | App Runner / ECS Fargate |
| Queue | Pub/Sub / Cloud Tasks | SQS |
| Database | Cloud SQL (Postgres) | RDS (Postgres) |
| Gateway | API Gateway | API Gateway |
| Logs and metrics | Cloud Logging / Monitoring | CloudWatch |
| Secrets | Secret Manager | Secrets Manager |

Most of these are easy to swap because the application code does not depend on them: Docker, Postgres and logs written as JSON to standard output work the same everywhere. The exception is the queue, whose client library is provider-specific. A small interface in front of it, like the `PortfolioOptimizer` interface used for optimization methods, keeps a provider change to one class.

**Why Render for the test deployment?** A public demo only needs to run one container, and Render does that directly from the repository. It is not the production choice: it lacks the access control, private networking and compliance record of a major cloud, as well as the queue, managed database and secrets service the rest of this design uses.

## 6. Delivery: CI/CD and environments

- **GitHub Actions:** lint (ruff), type-check (mypy), tests (unit, optimizer property tests, API) and image build on every PR. Add image vulnerability scanning (Artifact Registry scanning or Trivy) before deploys.
- **Environments:** `dev` → `staging` → `prod`, in separate GCP projects, all defined in **Terraform** so every environment is reproducible and every change is reviewed.
- **Rollouts:** every deploy creates a new Cloud Run *revision*. Production shifts traffic gradually (e.g. 5% → 50% → 100%), and rollback means routing traffic back to the previous revision.
- **Auth for CI:** Workload Identity Federation, so no long-lived service-account keys are stored in GitHub.

### Model governance (changes that alter weights)

Code changes and **model changes** carry different risks. Any change that can alter output weights (shrinkage intensity, solver, estimators, constraints) bumps `model_version` and goes through:
1. **A backtest report** comparing old vs new on historical data (returns, volatility, turnover, concentration).
2. **Shadow mode:** the new version runs alongside production on real requests, with results stored and compared but not served.
3. **Explicit sign-off** from the investment team, then a gradual traffic shift.

## 7. Observability

- **Logs:** structured JSON with `request_id`, `model_version`, problem size and solve time. Cloud Logging indexes these fields with no extra setup.
- **Metrics and traces:** OpenTelemetry → Cloud Monitoring / Cloud Trace. Key metrics: latency p50/p95/p99, error rate by `code`, solver failures, infeasible-request rate, invariant-check failures (expected to be zero), queue depth and job age.
- **SLOs:** e.g. 99.9% availability and p95 < 1 s for sync requests, and every batch job finished before its cutoff. Error-budget alerts go to on-call.
- **Error tracking:** Sentry or Cloud Error Reporting for stack traces.

## 8. Security

- Auth at the gateway (API keys for partners, OAuth2/OIDC for internal users) and per-client quotas.
- Least-privilege service accounts per component; secrets in **Secret Manager**.
- Private networking between services and the database (Serverless VPC Access); the database is never public.
- TLS everywhere (Cloud Run default); input limits enforced in both the gateway and the application.
- Audit records are append-only, and access to them is itself logged.

## 9. Rollout plan

| Phase | Scope |
|---|---|
| **Now (take-home)** | Containerized stateless API (deployed on Render), CI on GitHub Actions, structured logs, request IDs, `model_version`, invariant checks, bounded inputs. |
| **Next** | API Gateway with auth and quotas, Terraform with staging/prod, Postgres audit store, `/v1` versioning, OpenTelemetry and SLO alerts. |
| **Later** | Market-data ingestion and estimates cache, async job path, shadow-mode model releases, internal dashboard, and factor-model covariance for large universes. |
