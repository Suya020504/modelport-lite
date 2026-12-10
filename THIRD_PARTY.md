# Third-Party Open Source Notices (`THIRD_PARTY.md`)

All third-party open-source packages, container images, Terraform providers, and DevSecOps tools used in **ModelPort Lite** are listed below with pinned versions and licenses.

## 1. Python Application & Test Dependencies

| Package | Pinned Version | License | Source / Upstream | Role |
|---|---|---|---|---|
| fastapi | 0.162.0 | MIT | https://github.com/fastapi/fastapi | AI Gateway & Mock LLM API framework |
| starlette | 1.3.1 | BSD-3-Clause | https://github.com/encode/starlette | ASGI web toolkit |
| pydantic | 2.14.2 | MIT | https://github.com/pydantic/pydantic | Request/response schema validation |
| uvicorn | 0.54.0 | BSD-3-Clause | https://github.com/encode/uvicorn | ASGI HTTP server |
| httpx | 0.28.1 | BSD-3-Clause | https://github.com/encode/httpx | Async HTTP client to mock upstreams |
| redis (redis-py) | 8.2.0 | MIT | https://github.com/redis/redis-py | Redis prompt cache client |
| psycopg[binary] | 3.3.9 | LGPL-3.0-only | https://github.com/psycopg/psycopg | PostgreSQL driver (dynamic import) |
| psycopg-pool | 3.3.3 | LGPL-3.0-only | https://github.com/psycopg/psycopg | PostgreSQL connection pool |
| prometheus-client | 0.26.0 | Apache-2.0 | https://github.com/prometheus/client_python | Prometheus `/metrics` exposition |
| pydantic-ai-slim | 2.79.0 | MIT | https://github.com/pydantic/pydantic-ai | HITL AIOps SRE Agent harness (`DeferredToolRequests`, `UsageLimits`, `FunctionModel`) |
| pydantic-graph | 2.79.0 | MIT | https://github.com/pydantic/pydantic-ai | Typed agent state-machine execution engine |
| genai-prices | 0.3.0 | MIT | https://github.com/pydantic/genai-prices | Open-source real LLM input/output token pricing catalog |
| openai | 3.66.0 | Apache-2.0 | https://github.com/openai/openai-python | Optional OpenAI provider transport for PydanticAI live mode |
| anthropic | 2.18.0 | MIT | https://github.com/anthropics/anthropic-sdk-python | Optional Anthropic provider transport for PydanticAI live mode |
| anyio | 4.13.0 | MIT | https://github.com/agronholm/anyio | Async testing support (dev/test only) |
| pytest | 9.2.0 | MIT | https://github.com/pytest-dev/pytest | Unit & concurrency test runner (dev/test only) |
| fakeredis | 2.41.0 | BSD-3-Clause | https://github.com/cunla/fakeredis-py | In-memory Redis test double (dev/test only) |

## 2. Container Base Images & Infrastructure Services

| Component | Image / Version | License | Source / Upstream | Role |
|---|---|---|---|---|
| Python slim | `python:3.12-slim` | PSF-2.0 | https://hub.docker.com/_/python | Gateway & Mock LLM runtime base |
| PostgreSQL | `postgres:16-alpine` | PostgreSQL License | https://www.postgresql.org/ | Department budget ledger & append-only audit log |
| Redis | `redis:7-alpine` | RSALv2 / SSPLv1 | https://redis.io/ | Exact-match prompt cache |
| Nginx | `nginx:1.27-alpine` | 2-clause BSD | https://nginx.org/ | TLS termination & reverse-proxy load balancer |
| Keepalived | Ubuntu 24.04 pkg | GPL-2.0-or-later | https://www.keepalived.org/ | VRRP VIP failover (unmodified OS package) |
| Prometheus | `prom/prometheus:v2.54.1` | Apache-2.0 | https://prometheus.io/ | Time-series scraping & burn-rate alerts |
| Grafana | `grafana/grafana:11.2.0` | AGPL-3.0-only | https://grafana.com/ | AX Operations Portal dashboard (unmodified official image) |
| Node / Postgres / Redis Exporters | `node-exporter:v1.8.2`, `postgres-exporter:v0.15.0`, `redis_exporter:v1.62.0` | Apache-2.0 / MIT | https://github.com/prometheus | Host, DB, and Redis metric collection |

## 3. IaC, Policy, Load Testing & Security Tooling

| Tool | Version | License | Source / Upstream | Role |
|---|---|---|---|---|
| Terraform Provider for CloudStack | `~> 0.5.0` | MPL-2.0 | https://registry.terraform.io/providers/cloudstack/cloudstack | Solid Cloud 5-VM HA IaC provisioning |
| TFLint | `v0.54.0` (pinned in CI) | MPL-2.0 | https://github.com/terraform-linters/tflint | Terraform static linting |
| Trivy | `v0.35.0` action (`exit-code: 1` blocking) | Apache-2.0 | https://github.com/aquasecurity/trivy | Blocking IaC (`terraform`/`app`/`compose`) & multi-stage container image CVE scan (`--ignore-unfixed`) |
| OPA Conftest | `v0.56.0` | Apache-2.0 | https://github.com/open-policy-agent/conftest | Policy as Code whitelist enforcement on Terraform plans |
| Promtool (Prometheus) | `v2.55.1` (pinned in CI) | Apache-2.0 | https://prometheus.io/ | CI Prometheus alert rule syntax & unit testing |
| Gitleaks | `8.30.1` / `gitleaks-action@v2` | MIT | https://github.com/gitleaks/gitleaks | Git full-history secret scanning |
| k6 | `0.53.0` (`grafana/k6:0.53.0`) | AGPL-3.0-only | https://k6.io/ | Staged Closed/Open-Model load & S4 security simulation tool (test CLI only) |
| Karrot SEED Design System (`@seed-design/css` token subset) | `v3` (token subset adapted) | Apache-2.0 | https://github.com/daangn/seed-design | Semantic color, 7-step static typography (`t1..t9`), and 4-step radius token architecture adapted into local zero-CDN CSS in `app/gateway/static/console.html` (**Modified**: brand primary tokens overridden from Karrot Orange to ModelPort Cobalt `#135fcd`/`#41a2f9` and palette constrained to 12 semantic tokens per theme for Strict Hash CSP `default-src 'none'`; Copyright Daangn Inc.) |

> **Reference Notice**: Solid Cloud CloudStack provider compatibility patterns (`cloudstack/cloudstack ~> 0.5.0`, `is_source_nat` data source workaround) were verified against the Dankook University course reference repository (`https://github.com/dku-infra-course/lab1`). All ModelPort Lite application source code, Terraform configurations, OPA policies, Grafana dashboards, tests, and documentation were authored independently for this individual assignment.
