# ModelPort Lite — Enterprise AI FinOps, Security Guardrail & Zero-Downtime Gateway

> **Cloud SRE · Backend · AI Platform Engineering Portfolio**  
> *(2026-2 단국대학교 「인프라 설계 및 구축」 최종 프로젝트 — Solid Cloud 4-VM 3계층 IaC 실측 완료)*

기업 전사에 생성형 AI(상용 Frontier LLM + 사내 경량 sLLM)를 도입할 때 발생하는 **3대 운영 리스크 — ① 동시성 예산 폭주(FinOps), ② 개인정보·비밀키(PII) 유출, ③ 서버·모델·캐시 복합 장애**를 5단계 검문소 AI Gateway와 100% Terraform IaC(4-VM) 위에서 통제하고 정량 수치로 검증한 프로덕션 지향 AX 운영 플랫폼입니다.

*(※ 본 저장소의 모든 부서·API 키·프롬프트·토큰 단가는 **100% 합성/모의 데이터**이며, 실제 개인정보·유료 과금·운영 자격증명은 코드·문서·Git 이력 어디에도 포함하지 않습니다.)*

---

## 1. Interactive Control Console Preview (v6 · Zero-CDN Strict Hash CSP)

> 외부 CDN·폰트·인라인 `style` 속성 **0건**으로 구성된 단일 HTML 제어 허브([`app/gateway/static/console.html`](app/gateway/static/console.html)).  
> **실 OpenAI `gpt-6.2-sol` ↔ Anthropic `claude-haiku-5-5` 답변 프리뷰**, **OpenAI SSE 스트리밍(`stream=true`)**, **`PydanticAI` HITL SRE 에이전트(`OpenAIResponsesModel`)**, 실시간 **보안 X-Ray 우회 탐지기**, **30셀 동시성 매트릭스**, **기업 규모(1×/10만/100만 콜) FinOps ROI 환산기**, **15초 자동 투어**를 제공합니다.

| Studio Light Mode (포트폴리오·보고서용) | True Obsidian Dark Mode (관제실·운영용) |
|---|---|
| ![ModelPort Lite Studio Light Console](evidence/console_paper_report.png) | ![ModelPort Lite Obsidian Dark Console](evidence/console_graphite_live.png) |

---

## 2. Core Engineering Challenges & Quantitative Proof

단순 기능 구현을 넘어 **3개 독립 AI 레드팀 감사(SRE/DevSecOps · 빅테크 채용 면접관 · 시니어 Product UX)**를 거쳐 동시성, 보안, IaC 정책, 관측성 약점을 집요하게 보완했습니다.

| 영역 | 해결한 엔지니어링 문제 | 핵심 구현 메커니즘 | 정량 검증 결과 |
|---|---|---|---|
| **Concurrency & FinOps Ledger** | 다중 노드 동시 폭주 시 예산 초과, 월말 미초기화, `kill -9` 고아 예약금 누수·지연 정산 이중차감, 동시 재시도 이중 과금 | PostgreSQL `SELECT ... FOR UPDATE` + `CHECK(spent+reserved<=limit)` + UTC 월 자동 롤오버 + `budget_reservations` TTL 회수(`DELETE ... RETURNING`) + **원자적 `Idempotency-Key` (`409` 경합 / `422` 본문 불일치)** + 80% Soft-Cap `sllm` 정책 라우팅 | **실 PostgreSQL 16(`modelport_app` 최소권한) CI** 20스레드 Barrier 초과 승인 **0건** · `DELETE audit_logs` 거부 · 월 롤오버/지연정산/멱등성 전량 PASS |
| **Zero-Persistence PII Security** | 전각·제로폭·유니코드 대시·혼합구분자·`+82`·15자리 Amex 우회 유출, 소수점 카드 오탐, 응답 PII 에코, ReDoS | 길이 상한 선검사 + NFKC/ZW/유니코드 대시 정규화 + **Luhn(15/16자리) & 소수점 배제** + 출력 `redact_pii()`(`X-ModelPort-Output-Redacted: true`) + 원문 컬럼 제거 append-only `audit_logs` | Solid Cloud S4 **PII `200` 통과 0건 · DB/Redis 원문 0건** · 검증 코퍼스(2차 레드팀 우회 5종 포함) 100% 차단 · 유출 키 **`< 1초` `355/355` `401`** · 정기 교체 `grace_seconds` 지원 |
| **Performance & FinOps ROI** | 사내 반복 질의의 고단가 중복 과금 및 지연 | 부서 격리 Redis 정확 캐시(`mp:v1:{dept}:{model}:{ver}:{sha256}`, TTL 600s) + Redis 장애 `<= 0.25s` 5s 서킷브레이커 우회 | Solid Cloud k6 실측<sup>1</sup>: **`28.94 → 32.55 RPS (+12.5%)`**, 평균 지연 **`-32.2%`**, 캐시 적중 **`33.67%`**, 모의 단가 **`-28.6%`** |
| **3-Layer HA & DR** | Edge 중단, 상용 LLM `503`, Redis 중단, DB 손상/변조 | Keepalived VRRP(Nginx+Gateway 이중 헬스체크) + Nginx LB + `sllm` 1회 자동 폴백 + W14 체크섬 검증 `backup/restore.sh` + 크론 자동화 | Solid Cloud 실측: 내부 VIP 전환 **`2s`**(`curl 000→200`) · `sllm` 폴백 **`100%`** · 카나리 복원 **`RPO 2s / RTO 2s`**(설계 크론 `<=15m`) · 변조 **`exit 2`** |
| **PydanticAI HITL AIOps Agent & Multi-Vendor Live LLM** | W14 AIOps 읽기/변경 권한 분리, 실 LLM 크로스벤더 장애 대응, OpenAI SDK 스트리밍·셀프 팀 사용량 집계 | 오픈소스 **`pydantic-ai-slim==2.79.0`** (`OpenAIResponsesModel` + `@agent.tool` 읽기 3종 + `requires_approval=True` 변경 3종 → `DeferredToolRequests` / `DeferredToolResults` + `UsageLimits`) · **OpenAI `gpt-6.2-sol`(`reasoning_effort="low"`) ↔ Anthropic `claude-haiku-5-5`(`thinking: disabled`) 크로스벤더 자동 폴백** · **OpenAI SSE `stream=true`** · `genai-prices` 실단가 · `GET /v1/usage/me` · OpenAI SDK `Bearer` 호환 | 단위 **73/73 PASS** (HITL 정지·승인·거부 + OpenAI→Claude 폴백 + GPT-6 Chat/Responses + SSE 가드레일·캐시) · 로컬 `.env` 실 `gpt-6.2-sol` ↔ `claude-haiku-5-5` 및 실 PydanticAI Responses API 툴콜 실증 |
| **100% IaC & Blocking DevSecOps** | 콘솔 수동 드리프트, Docker의 `ufw` 우회, 취약 설정·이미지·시크릿 유출 | CloudStack Terraform 모듈 + `00-` SSH 하드닝 + `network_mode: host` + `ufw` + **멀티스테이지 Docker & Compose 자원 상한** + **Blocking Trivy Config & Image(`--ignore-unfixed`)** + **OPA Whitelist (`R1~R5`)** + **Promtool(21규칙 Fast+Slow Burn)** + **Gitleaks** | Solid Cloud `destroy → apply → /readyz 200` **인프라 Cold RTO `506s` (8m 26s)** · GitHub Actions **5개 잡 전량 GREEN** |

> <sup>1</sup> **측정 방법론 투명 공개**: k6 실측은 고정 VU(`10→30→60 VU`) Closed-Model 기준이므로 캐시 적중으로 평균 지연이 감소한 만큼 처리량(RPS)이 상승했습니다. 나머지 `66.33%` 고유 질의(MISS)는 `mock-frontier(350±50ms)`를 경유하므로 `p95`는 `424.9 → 423.7ms`로 유지됩니다. 자세한 분석은 [`docs/ADR.md`](docs/ADR.md)와 [`docs/INTERVIEW_FAQ.md`](docs/INTERVIEW_FAQ.md)를 참고하세요.

---

## 3. Architecture & 5-Stage Guardrail Pipeline

![Solid Cloud 4-VM 3계층 아키텍처](docs/diagrams/architecture-4vm.svg)

![ModelPort Lite 5단계 검문소 파이프라인](docs/diagrams/pipeline-5step.svg)

![DevSecOps CI/CD 및 AIOps 흐름](docs/diagrams/devsecops-cicd.svg)

![FinOps 캐시 적중률 × sLLM 오프로딩 민감도 및 손익분기 차트](docs/diagrams/finops-sensitivity.svg)

---

## 4. Deep-Dive Engineering Docs (Portfolio & Rubric)

| 문서 | 핵심 내용 | 대상 독자 |
|---|---|---|
| **[`docs/ADR.md`](docs/ADR.md)** | 핵심 5대 아키텍처 의사결정 기록 (기각 대안 · 되돌림 기준 · PII Bypass Matrix 포함) | 시니어 면접관 · 아키텍트 |
| **[`docs/INTERVIEW_FAQ.md`](docs/INTERVIEW_FAQ.md)** | 기술 면접 레드팀 10대 심화 Q&A + 3분 라이브 콘솔 데모 스크립트 | 채용 담당자 · 기술 면접 |
| **[`docs/REPORT.md`](docs/REPORT.md)** / **[`docs/REPORT.pdf`](docs/REPORT.pdf)** | Solid Cloud 4-VM 실측 수치, FinOps 경제성, 8대 영역 종합 보고서 (1:1 일치) | 과제 평가자 · 리드 엔지니어 |
| **[`scenarios/S1_failover_postmortem.md`](scenarios/S1_failover_postmortem.md)** | 3중 복합 장애(VIP `2s` · `sllm` 폴백 · Redis `BYPASS` · 백업/복원) W14 7섹션 포스트모템 | SRE · 인프라 운영 |
| **[`scenarios/S4_security_postmortem.md`](scenarios/S4_security_postmortem.md)** | 키 유출(`<1s 401`) · PII 0건 저장 · Egress 차단 · S4 오탐 근본원인 교정 포스트모템 | 보안 · DevSecOps |
| **[`docs/finops_analysis.md`](docs/finops_analysis.md)** | 5,000명(월 110만 건) 손익분기(`3.23%`) 및 캐시 적중률별 순절감(`40.2%`) 분석 | FinOps · 플랫폼 기획 |
| **[`ai-log.md`](ai-log.md)** | 1파일 1AI 분업, `.claude/settings.json` W14 하네스, **AI 오류 포착·교정 11건** | AI 엔지니어링 검증 |

---

## 5. Known Limitations & Production Upgrade Path (정직한 한계 공개)

포트폴리오의 신뢰성은 "무엇을 해냈는가"만큼 **"현재 구조의 한계와 상용 전환 시 무엇을 바꿔야 하는지 아는가"**에서 결정됩니다.

1. **PostgreSQL 단일 노드 SPOF (`data-core-1`)**: 학생 쿼터(`6 vCPU / 12 GiB`) 제약으로 자동 승격(Patroni) 대신 `SELECT ... FOR UPDATE` + Fail-Closed(`503`) + W14 15분 주기 `pg_dump` 검증으로 구성했습니다. 5만 명 상용 전환 시 **Patroni + HAProxy Primary-Standby**와 하이브리드 Redis/PG 원장으로 확장합니다.
2. **Solid Cloud 외부 `443` 단일 포워딩 제약**: CloudStack 학생 쿼터의 단일 Source NAT IP는 외부 `443`을 `edge-app-1`에만 포워딩하므로 Keepalived VIP(`.100`) `2초` 자동 전환은 내부망 기준 실측이며, 외부 경로는 `443`/`8443`으로 분리했습니다. 상용 클라우드(AWS/NCP) 이전 시 매니지드 **ALB/NLB + HPA**로 대체합니다.
3. **정규식 기반 PII 탐지 경계**: 검증 코퍼스 기준 구조화 PII(주민번호·Luhn 15/16자리 카드·국내/`+82` 전화·이메일·API키)와 전각/제로폭/유니코드 대시/혼합구분자 우회·응답 에코 마스킹은 100% 차단하지만, 비정형 자연어 문맥 기밀(연봉·인사평가 문맥)이나 Base64 인코딩 우회는 상용 전환 시 Stage 2.5 한국어 NER/DLP(Presidio/KoNER) 필터 결합이 필요합니다.
4. **OpenAI API 호환 범위 및 합성 단가 환경**: 현재 게이트웨이는 `prompt`, 텍스트 기반 `messages[]`, **OpenAI SSE 스트리밍(`stream=true`, 출력 PII 마스킹 후 청크 송출)**, `Authorization: Bearer`, `GET /v1/models`, `GET /v1/usage/me`를 지원하며, 멀티모달 이미지/오디오 배열 `content[]`는 비범위입니다. 보고서의 FinOps 비용·Solid Cloud 부하 지표는 모의 업스트림과 합성 단가표 기준 실증입니다.

---

## 6. 30-Second Local Quickstart

```bash
# 1. 의존성 설치 및 단위·보안·동시성·PydanticAI HITL·GPT-6·SSE 테스트 (73 passed; 실 PG16 modelport_app CI 2 passed = 75건)
pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python -m pytest -v

# 2. 원클릭 로컬 실행 (Git 제외 .env에 OPENAI_API_KEY/ANTHROPIC_API_KEY 넣으면 실AI 모드, 없으면 자동 Mock 0원 모드)
python scripts/run_live_local.py
# 브라우저에서 http://127.0.0.1:8000/ 접속 -> 상단 [▶ 15초 자동 투어] 및 하단 [AI SRE 진단 실행] 클릭!

# 3. FinOps 민감도 분석 및 SVG 차트 재실행
python scripts/analyze_finops.py --baseline evidence/k6_baseline.json --improved evidence/k6_improved.json --out docs/finops_analysis.md --svg docs/diagrams/finops-sensitivity.svg
```

### Solid Cloud Terraform 배포 (DKU OpenVPN 연결 후)
```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars   # 실제 키 입력 (.gitignore + .claude/settings.json 보호)
terraform init && terraform fmt -check -recursive && terraform validate
terraform plan -out=tf.plan && terraform show -json tf.plan > tfplan.json
conftest test tfplan.json -p ../policy/
terraform apply tf.plan
```

---

## 7. Repository Structure
```text
modelport-lite/
├─ README.md · SPEC.md · CLAUDE.md · AGENTS.md · ai-log.md · THIRD_PARTY.md
├─ .claude/settings.json        # W14 AIOps 3단계 하네스 (deny → ask → allow)
├─ .github/workflows/ci.yml     # Gitleaks · Terraform/TFLint/Blocking Trivy Config/OPA/Promtool · Multi-Stage Image/Trivy · Unit(73) · Real PG16 RBAC & Concurrency
├─ terraform/                   # Solid Cloud CloudStack ~> 0.5.0 4-VM 모듈 + cloud-init(00- SSH 하드닝) + UFW
├─ policy/                      # OPA Conftest 화이트리스트 정책(terraform.rego) + 정상/위반 픽스처
├─ app/                         # FastAPI Gateway (5단계 파이프라인 + OpenAI SSE + PydanticAI HITL + Strict-CSP v6 콘솔) & Mock LLM 2종 (멀티스테이지 Dockerfile)
├─ config/                      # Nginx(TLS/LB) · Keepalived(이중 헬스체크) · Prometheus(21규칙 Fast+Slow Burn) · Grafana(5섹션 29패널 · W02 RAM/Disk 포함)
├─ docker-compose*.yml          # 로컬 통합 + VM별(edge/data/ops) host-network Compose (전 서비스 CPU/RAM 자원 상한 적용)
├─ scripts/                     # deploy_to_vms.sh · run_solidcloud_all.sh · verify_terraform_idempotence.sh · backup/restore.sh · build_report_pdf.py · package_submission.ps1
├─ tests/                       # unit(73건) · integration(실 PostgreSQL 16 modelport_app 최소권한 동시성 2건) · prometheus(promtool 5건) · k6 Closed/Open-Model & S4
├─ docs/                        # REPORT.md/pdf · ADR.md · INTERVIEW_FAQ.md · finops_analysis.md · diagrams/
├─ scenarios/                   # S1(3중 복합 장애) · S4(보안 사고) W14 7섹션·원인 3분류 포스트모템
└─ evidence/                    # 마스킹된 콘솔/Grafana 캡처 · CI/OPA 로그 · Solid Cloud 실측 원본 10종
```
