# Third-Party Open Source Notices (`THIRD_PARTY.md`)

These notices cover the direct dependencies, service images, design assets and inspection tools used for Suya AI Desk. The repository and API identifiers retain the earlier project code name modelport-lite.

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
| prometheus-client | 0.26.0 | Apache-2.0 AND BSD-2-Clause | https://github.com/prometheus/client_python | Prometheus `/metrics` exposition |
| pydantic-ai-slim | 2.79.0 | MIT | https://github.com/pydantic/pydantic-ai | HITL AIOps SRE Agent harness (`DeferredToolRequests`, `UsageLimits`, `FunctionModel`) |
| pydantic-graph | 2.79.0 | MIT | https://github.com/pydantic/pydantic-ai | Typed agent state-machine execution engine |
| genai-prices | 0.3.0 | MIT | https://github.com/pydantic/genai-prices | Open-source real LLM input/output token pricing catalog |
| openai | 3.66.0 | Apache-2.0 | https://github.com/openai/openai-python | Optional OpenAI provider transport for PydanticAI live mode |
| anthropic | 2.18.0 | Apache-2.0 | https://github.com/anthropics/anthropic-sdk-python | Optional Anthropic provider transport for PydanticAI live mode |
| anyio | 4.13.0 | MIT | https://github.com/agronholm/anyio | Async testing support (dev/test only) |
| pytest | 9.2.0 | MIT | https://github.com/pytest-dev/pytest | Unit & concurrency test runner (dev/test only) |
| fakeredis | 2.41.0 | BSD-3-Clause | https://github.com/cunla/fakeredis-py | In-memory Redis test double (dev/test only) |

## 2. Container Base Images & Infrastructure Services

| Component | Image / Version | License | Source / Upstream | Role |
|---|---|---|---|---|
| Python slim | `python:3.12-slim` | PSF-2.0 | https://hub.docker.com/_/python | Gateway & Mock LLM runtime base |
| PostgreSQL | `postgres:16-alpine` | PostgreSQL License | https://www.postgresql.org/ | Department budget ledger & append-only audit log |
| Redis | `redis:7-alpine` | Through 7.2.x BSD-3-Clause, 7.4.x RSALv2 or SSPLv1 | [Redis version-specific terms](https://redis.io/legal/licenses/) | Internal cache. The major-version tag can change. The experiment did not record the exact patch version. |
| Nginx | `nginx:1.27-alpine` | 2-clause BSD | https://nginx.org/ | TLS termination & reverse-proxy load balancer |
| Keepalived | Ubuntu 24.04 pkg | GPL-2.0-or-later | https://www.keepalived.org/ | VRRP VIP failover (unmodified OS package) |
| Prometheus | `prom/prometheus:v2.54.1` | Apache-2.0 | https://prometheus.io/ | Time-series scraping & burn-rate alerts |
| Grafana | `grafana/grafana:11.2.0` | AGPL-3.0-only | https://grafana.com/ | AX Operations Portal dashboard (unmodified official image) |
| Node Exporter | 1.8.2 | Apache-2.0 | [Source](https://github.com/prometheus/node_exporter/tree/v1.8.2) | Host metrics |
| PostgreSQL Exporter | 0.15.0 | Apache-2.0 | [Source](https://github.com/prometheus-community/postgres_exporter/tree/v0.15.0) | Database metrics |
| Redis Exporter | 1.62.0 | MIT | [Source](https://github.com/oliver006/redis_exporter/tree/v1.62.0) | Cache metrics |

## 3. IaC, Policy, Load Testing & Security Tooling

| Tool | Version | License | Source / Upstream | Role |
|---|---|---|---|---|
| Terraform CLI | 1.9.8 (CI), 1.17.2 (local offline test) | BUSL-1.1 | [Terraform 1.9.8](https://github.com/hashicorp/terraform/blob/v1.9.8/LICENSE) | Plans and validates infrastructure. No CLI executable is bundled. |
| Terraform Provider for CloudStack | 0.5.0 (lock file) | Apache-2.0 | [Provider license](https://github.com/cloudstack/terraform-provider-cloudstack/blob/v0.5.0/LICENSE) | Solid Cloud, five virtual machines and network resources |
| TFLint | 0.54.0 | MPL-2.0 | [TFLint license](https://github.com/terraform-linters/tflint/blob/v0.54.0/LICENSE) | Recursive Terraform linting |
| Trivy | CLI 0.77.0 · [setup-trivy](https://github.com/aquasecurity/setup-trivy) 0.2.6 · [trivy-action](https://github.com/aquasecurity/trivy-action) 0.36.0 | Apache-2.0 | https://github.com/aquasecurity/trivy | Terraform and Dockerfile HIGH/CRITICAL misconfigurations, fixable HIGH/CRITICAL findings in two images |
| OPA Conftest | `v0.56.0` | Apache-2.0 | https://github.com/open-policy-agent/conftest | Policy as Code whitelist enforcement on Terraform plans |
| Promtool (Prometheus) | `v2.55.1` (pinned in CI) | Apache-2.0 | https://prometheus.io/ | CI Prometheus alert rule syntax & unit testing |
| Gitleaks | 8.30.1 | MIT | https://github.com/gitleaks/gitleaks | Git scan of all fetched refs with redacted output and a checksum-verified CLI |
| Docker Compose | v5.1.3 in the reference CI run | Apache-2.0 | [Source](https://github.com/docker/compose) | Validate five Compose configurations and check privileged mode. |
| GitHub Actions checkout / setup-python | 7.0.1 / 7.1.0 | MIT | [checkout](https://github.com/actions/checkout/tree/v7.0.1), [setup-python](https://github.com/actions/setup-python/tree/v7.1.0) | CI source checkout and Python environment |
| Terraform / TFLint setup actions | 4.0.1 / 6.3.2 | MPL-2.0 / MIT | [setup-terraform](https://github.com/hashicorp/setup-terraform/tree/v4.0.1), [setup-tflint](https://github.com/terraform-linters/setup-tflint/tree/v6.3.2) | CI tools |
| k6 | `0.53.0` (`grafana/k6:0.53.0`) | AGPL-3.0-only | https://k6.io/ | Staged Closed/Open-Model load & S4 security simulation tool (test CLI only) |
| Karrot SEED Design System (`@seed-design/css` token subset) | `v3` (token subset adapted) | Apache-2.0 | https://github.com/daangn/seed-design | Semantic color, 7-step static typography (`t1..t9`), and 4-step radius token architecture adapted into local zero-CDN CSS in `app/gateway/static/console.html` (**Modified**: brand primary tokens overridden from Karrot Orange to ModelPort Cobalt `#135fcd`/`#41a2f9` and palette constrained to 12 semantic tokens per theme for Strict Hash CSP `default-src 'none'`; Copyright Daangn Inc.) |
| Lucide Icons (inline SVG subset) | `v0.469.0` | ISC | https://github.com/lucide-icons/lucide | Uniform `24×24` stroke-based inline SVG icons embedded statically in `app/gateway/static/console.html`, in the offline walkthrough (`00_먼저_열기.html`) and architecture diagrams (`docs/diagrams/*.svg`) with zero external CDN requests (Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2022 as part of Feather (MIT); all other copyright (c) for Lucide are held by Lucide Contributors 2022) |

### Local tools and type used for the demo (2026-12-13)

| Resource | Local version | License | Use |
|---|---|---|---|
| [Playwright for Python](https://github.com/microsoft/playwright-python) | 1.65.2 | Apache-2.0 | Operated the local Chrome demo and verified both themes. |
| [Noto Sans KR](https://github.com/notofonts/noto-cjk) | 2.04 | SIL Open Font License 1.1 | Locally installed Korean type used in the recording, graphics and report. |
| [FFmpeg](https://ffmpeg.org/) | 8.1.1 essentials | GPL-3.0-or-later for this local build | Encoded the 1080p H.264 video and verified the output. |

The video uses a local mock session and graphics drawn for this project. Its two final comparisons use the Solid Cloud measurements in `evidence/`. The archive contains the rendered video. It does not bundle these tools or a standalone font file.

> **Reference & Architecture Benchmarking Notice**:
> 1. Solid Cloud CloudStack provider compatibility patterns (`cloudstack/cloudstack ~> 0.5.0`, `is_source_nat` data source workaround) and W14 postmortem structure were verified against the Dankook University course reference repository (`https://github.com/dku-infra-course/lab1`).
> 2. The department usage illustration (`docs/diagrams/team-usage.svg`) is original and uses only synthetic test results. [Operational and product references](docs/ADOPTION.md) informed the evaluation. The dashboard does not embed any of the referenced services or import employee data.
> 3. **Non-Affiliation Notice**: Suya AI Desk is an independent university final-project artifact and is not affiliated with, endorsed by, or sponsored by Daangn Inc. (Karrot), Lucide Contributors, Amazon Web Services, or any referenced enterprise.

### Architecture plates and optional private viewer

| Component | Version | License | Use and source |
|---|---|---|---|
| [Pretendard](https://github.com/orioncactus/pretendard) | 1.3.9 | SIL OFL 1.1 | Diagram labels and headings. |
| [Paperlogy](https://freesentation.blog/paperlogyfont) | 1.001 | SIL OFL 1.1 | Diagram headings. |
| [Montserrat](https://github.com/JulietaUla/Montserrat) | 9.000 | SIL OFL 1.1 | Step markers on the plates. |
| [node-pty](https://github.com/microsoft/node-pty) | 1.1.0 | MIT | Optional local Claude Code terminal adapter. No copies of the package or its native binaries are distributed. |
| [Node.js](https://nodejs.org/) | 24.21.0 | MIT and [bundled notices](https://github.com/nodejs/node/blob/v24.21.0/LICENSE) | Locally installed runtime for the optional terminal reader. |

The diagrams use the same [Lucide icons and notices](docs/licenses/LUCIDE-LICENSE.txt) listed below. The layouts and labels were drawn for this submission from the Terraform configuration, application code, and test records. Font files and the design reference are not distributed.

### Tool and image scope

Package versions come from the requirement files, installed Python metadata and the referenced CI run. The Compose files reference external images. This source archive does not package their binaries, VM images, installed dependencies, fonts, private keys or runtime volumes. Grafana and k6 were used as separate, unmodified tools during the lab. The Redis deployment was an internal cache for the project. Recheck the exact image versions and terms before redistributing or operating a new deployment.

## 4. Design assets and notices

The [SEED license text](docs/licenses/SEED-LICENSE.txt) and [Lucide 0.469.0 notice](docs/licenses/LUCIDE-LICENSE.txt) are included in this repository.

### Karrot SEED Design System v3 (`@seed-design/css` adapted semantic token subset — Apache License 2.0)
- Copyright Daangn Inc. Licensed under the Apache License, Version 2.0 (`http://www.apache.org/licenses/LICENSE-2.0`).
- **State of Modifications (Apache-2.0 §4(b))**: Adapted as a zero-CDN static 12-token CSS variable subset in `app/gateway/static/console.html` with brand primary color tokens overridden to `#135fcd` (light) / `#41a2f9` (dark) to satisfy `Content-Security-Policy: default-src 'none'`. Distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND.

### Lucide Icons (`v0.469.0` inline SVG subset — ISC License & Feather MIT Notice)
```text
ISC License

Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2022 as part of Feather (MIT).
All other copyright (c) for Lucide are held by Lucide Contributors 2022.

Permission to use, copy, modify, and/or distribute this software for any purpose with or without
fee is hereby granted, provided that the above copyright notice and this permission notice appear
in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS
SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE
AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT,
NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE
OF THIS SOFTWARE.
```

## Usage and exchange-rate interfaces

[Frankfurter](https://frankfurter.dev/) provides public USD/KRW reference data for the opt-in online classroom run. [Twelve Data](https://twelvedata.com/docs) is an optional account-based quote source. The [OpenAI organization API](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs) and [Claude Console Analytics API](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api) are optional server-side integrations. Access to external services is subject to each provider's terms. No account credentials or company statements are bundled. [Scope and verification](docs/METERING.md)
