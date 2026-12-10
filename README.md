# ModelPort Lite — Enterprise AI FinOps, Security Guardrail & 5-VM HA Gateway

> **Cloud SRE · Backend · AI Platform Engineering Portfolio**  
> **Public GitHub Repository**: `https://github.com/Suya020504/modelport-lite` · **DevSecOps CI (5/5 GREEN)**: `https://github.com/Suya020504/modelport-lite/actions`  
> *(2026-2 단국대학교 「인프라 설계 및 구축」 최종 프로젝트 — Solid Cloud 2.0 **5-VM HA `8 vCPU / 16 GiB`** 실측 완료 · 11/11 자원 정리 완료 · 직전 v1 4-VM 기준선 `evidence/4vm_baseline_archive/` 보존)*

기업 전사에 생성형 AI(상용 Frontier LLM + 사내 경량 sLLM)를 도입할 때 발생하는 **3대 운영 리스크 — ① 동시성 예산 폭주(FinOps), ② 개인정보·비밀키(PII) 유출, ③ 서버·모델·캐시·DB 복합 장애**를 5단계 검문소 AI Gateway와 100% Terraform IaC(**5-VM HA: Edge 2대 + PostgreSQL 16 Primary/Standby 2대 + Ops 1대**) 위에서 통제하고 정량 수치로 실증한 AX 운영 플랫폼입니다.

*(※ 본 저장소의 모든 부서·API 키·프롬프트·토큰 단가는 **100% 합성/모의 데이터**이며, 실제 개인정보·유료 과금·운영 자격증명은 코드·문서·Git 이력·제출 ZIP 어디에도 포함하지 않습니다.)*

---

## 1. Interactive Control Console & Operational Intelligence Hub (v7 · Karrot SEED v3 · Strict Hash CSP)

> 외부 CDN·폰트·인라인 `style` 속성 **0건**(`default-src 'none'`)으로 구성된 단일 HTML 제어·운영 인사이트 허브([`app/gateway/static/console.html`](app/gateway/static/console.html), [`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md)).  
> - **당근 SEED Design System v3 정적 시맨틱 토큰 이식 (`Apache-2.0`)**: 실브라우저 DOM 계산 스타일 감사([`scripts/audit_seed_design.py`](scripts/audit_seed_design.py), [`evidence/seed_design_dom_audit.json`](evidence/seed_design_dom_audit.json)) 기준 렌더링 고유 색상 **`26/27색 → 12색`**, 글자 크기 **`12종(반픽셀 5종) → 7종(정수 스케일)`**, 모서리 반경 **`6종 → 4종`**으로 압축하고 AI 슬롭(크림색 배경·추상 홍보 문구)을 제거했습니다.  
> - **운영 자동화 3축 통합 (`[운영 인사이트]` 탭)**: ① **결정론적 운영 브리핑(`GET /v1/ops/briefing`)**(`spent_usd` vs `reserved_usd`·만료 고아 예약금·503 장애 플래그·PII 급증 분리 진단), ② **근거 인용형 엔지니어링 세컨드 브레인(`GET /v1/brain/entries`, `POST /admin/brain/notes`)**(`ADR-001~006`·`S1/S4` 포스트모템·FinOps 모델·PII 차단 런북 메모·HITL 승인 이력 색인), ③ **실측 기반 표준 워크플로우 추천기(`GET /v1/recommendations/workflows` + `X-Workflow-ID`)**(`실측 표본 수집 전` vs `실측 표본 N건` 정직 표기 및 5단계 가드레일 보존 입력창 적용)를 단일 거버넌스 루프로 연결했습니다.

| SEED Cool Light (`게이트웨이 제어` 탭) | SEED Dark (`게이트웨이 제어` 탭) |
|---|---|
| ![ModelPort Lite SEED Light Console](evidence/console_paper_report.png) | ![ModelPort Lite SEED Dark Console](evidence/console_graphite_live.png) |

![ModelPort Lite Operational Intelligence Hub — Briefing · Engineering Second Brain · Workflow Recommender](evidence/console_ops_insights.png)

---

## 2. Core Engineering Challenges & Quantitative Proof (Solid Cloud 5-VM HA 실측)

3개 독립 벤더 AI(Google Gemini Pro · Anthropic Claude · OpenAI `gpt-6.2-sol`) 교차 레드팀 감사와 수업 원자료 기반 검증을 거쳐 동시성, 보안, IaC 정책, 관측성, 실험 통제 약점을 끝까지 보완했습니다.

| 영역 | 해결한 엔지니어링 문제 | 핵심 구현 메커니즘 | 정량 검증 결과 (5-VM HA 실측 `2026-12-09`) |
|---|---|---|---|
| **Concurrency & FinOps Ledger** | 다중 노드 동시 폭주 시 예산 초과, 월말 미초기화, `kill -9` 고아 예약금 누수·지연 정산 이중차감, 동시 재시도 이중 과금 | PostgreSQL 16 `SELECT ... FOR UPDATE` + `CHECK(spent+reserved<=limit)` + UTC 월 롤오버 + `budget_reservations` TTL 회수(`DELETE ... RETURNING`) + **원자적 `Idempotency-Key` (`409`/`422`)** + 80% Soft-Cap `sllm` 라우팅 | **실 PostgreSQL 16(`modelport_app` 최소권한) CI** 20스레드 Barrier 초과 승인 **0건** · `DELETE audit_logs` 거부 · 콘솔 HTTP 422 `pii_detected` vs `idempotency_payload_mismatch` 분리 Playwright E2E PASS |
| **Zero-Persistence PII Security** | 전각·제로폭·유니코드 대시·혼합구분자·`+82`·15자리 Amex 우회 유출, 소수점 카드 오탐, 응답 PII 에코, ReDoS | 길이 상한 선검사 + NFKC/ZW/유니코드 대시 정규화 + **Luhn(15/16자리) & 소수점 배제** + 출력 `redact_pii()` + 원문 컬럼 제거 append-only `audit_logs` | 5-VM S4 클린 실측: **`checks 100.00% (1,821/1,821)` · PII `200` 통과 0건 · 카드 오탐 0건(`card 12건`) · DB/Redis 원문 0건** · 구 키 `< 1초` **`990/990` `401`** · Prometheus **`inactive→pending→firing`** 타임스탬프 실측 |
| **Controlled Performance & FinOps ROI** | 사내 반복 질의 고단가 중복 과금 및 앱 수 vs 캐시 기여도 분리 검증 | 부서 격리 Redis 정확 캐시(`mp:v1:{dept}:{model}:{ver}:{sha256}`, TTL 600s) + cgroup v2 CPU 제한 실험 + Closed/Open-Model 부하 검증 | **W05**: `dev MISS 369ms → HIT 26.9ms(13.7×, $0) → fin MISS` 격리 실증 · **통제 `2×2` 요인 실험**: 캐시 단독 `avg -29.6% / 단가 -29.8%`, 2앱 `p95 -8~10ms` · **Open-Model**: `2,812 reqs`, **`dropped=0`**, `p95 453.4ms` · **CPU 제한(`0.25→1.00`)**: `45.87→221.69 RPS (4.83×)`, `p95 -81.1%` · **5-VM `$202/월` 손익분기 `5.10%` / 순절감 `38.3%`**<sup>1</sup> |
| **Edge + PG16 Streaming HA & DR** | Edge 중단, 상용 LLM `503`, Redis 중단, PG16 Primary 장애, 백업 변조 | Keepalived VRRP(이중 헬스체크) + Nginx LB + `sllm` 1회 자동 폴백 + **PG16 WAL 스트리밍 복제(`data-core-2`) + `psycopg 3` `target_session_attrs=read-write`** + W14 체크섬 검증 `backup/restore.sh` | **S1 Before(`20s` `HTTP 000`) → After 동시 20-VU**: `/healthz 55/55`, 채팅 `881/905 (97.35%)`, **`5xx 0건`**, `396` 폴백, Redis `BYPASS 200` · **PG16 Primary 중단→`pg_promote` `4s`→무재기동 양 Edge 자동 쓰기 RTO `12s` (`5/5` 카나리 무손실)** · W14 백업/복원 `31,059행` **`RPO 3s / RTO 2s`** · 변조 **`exit 2`** |
| **PydanticAI HITL AIOps & Ops Hub** | W14 AIOps 읽기/승인 권한 분리, 설계 근거 추적, 반복 업무 표준화, 실 LLM 크로스벤더 폴백 | 오픈소스 **`pydantic-ai-slim==2.79.0`** (`OpenAIResponsesModel` + 읽기 4종[`search_ops_second_brain` 포함] + `requires_approval=True` 변경 3종 + `UsageLimits`) · **운영 브리핑 · 세컨드 브레인 · 워크플로우 추천 3축** · **OpenAI `gpt-6.2-sol` ↔ Anthropic `claude-haiku-5-5` 폴백** · **OpenAI SSE `stream=true`** | 단위 **80/80 PASS** + 실 PG16 CI **2/2 PASS = 총 82건** · SEED v3 DOM 감사(`26→12색`, `12→7타이포`, `0 CSP 오류`) PASS |
| **100% IaC & Blocking DevSecOps** | 콘솔 드리프트, Docker `ufw` 우회, 취약 설정·이미지·시크릿 유출 | CloudStack 5-VM Terraform 모듈 + 5/5 `00-` SSH + VPN-only `ufw` + `network_mode: host` + **멀티스테이지 Docker(`cold 87s → cached 8s`, `uid=10001`, `pip_setuptools=0`)** + **Blocking Trivy Config & Image** + **OPA Whitelist(`R1~R5`)** + **Promtool(21규칙)** + **Gitleaks** | `terraform plan -detailed-exitcode = 0 (No changes.)` · `2→3` 확장 `exit 2` · `destroy 41s (REMAINING_STATE=0)` · v1 4-VM `destroy→apply→/readyz` Cold RTO `506s` 보존 · GitHub Actions **5개 잡 전량 GREEN** |

> <sup>1</sup> **실험 통제 및 SLO 판정 투명 공개**: 110초 k6 합산 비교(`evidence/k6_baseline.json` `3,107건` → `k6_improved.json` `3,556건`, `28.05→32.03 RPS +14.2%`, `avg -34.6%`, `hit 34.39%`, `cost -31.3%`)는 두 변경(앱 1→2대 + 캐시 OFF→ON)의 합산 효과이며, 개별 기여도는 `evidence/w13_factorial_2x2.log` 2×2 통제 실험으로 분리 검증했습니다. 또한 **110초 부하 시험 오류 `0/3,556`건은 단기 시험 결과이며, 30일 누적 가용성 SLO `99.5%` 달성 여부는 30일 운영 데이터가 없는 실습 환경이므로 미측정**으로 엄격히 분리 표기합니다.

---

## 3. Architecture & 5-Stage Guardrail Pipeline

![Solid Cloud 5-VM HA 3계층 아키텍처](docs/diagrams/architecture-5vm.svg)

![ModelPort Lite 5단계 검문소 파이프라인](docs/diagrams/pipeline-5step.svg)

![DevSecOps CI/CD 및 AIOps 흐름](docs/diagrams/devsecops-cicd.svg)

![FinOps 5-VM HA 캐시 적중률 × sLLM 오프로딩 민감도 및 손익분기 차트](docs/diagrams/finops-sensitivity.svg)

---

## 4. Deep-Dive Engineering Docs (Portfolio & Rubric)

| 문서 | 핵심 내용 | 대상 독자 |
|---|---|---|
| **[`docs/REPORT.md`](docs/REPORT.md)** / **[`docs/REPORT.pdf`](docs/REPORT.pdf)** | Solid Cloud 5-VM HA 실측 수치, `2×2` 요인 실험, PG16 페일오버, FinOps(`$202/월`), W01~W14 전체 매핑, 8대 영역 종합 보고서 (1:1 일치) | 과제 평가자 · 리드 엔지니어 |
| **[`docs/ADR.md`](docs/ADR.md)** | 핵심 6대 아키텍처 의사결정 기록 (PG16 Streaming Replication · 기각 대안 · 되돌림 기준 · PII Bypass Matrix 포함) | 시니어 면접관 · 아키텍트 |
| **[`docs/INTERVIEW_FAQ.md`](docs/INTERVIEW_FAQ.md)** | 기술 면접 레드팀 10대 심화 Q&A + 3분 라이브 콘솔 데모 스크립트 | 채용 담당자 · 기술 면접 |
| **[`scenarios/S1_failover_postmortem.md`](scenarios/S1_failover_postmortem.md)** | Before(`20s` 중단) vs After 동시 복합 장애(`55/55 healthz` · `396` 폴백) + PG16 `12s` 무재기동 쓰기 복구 + 백업/복원 W14 포스트모템 | SRE · 인프라 운영 |
| **[`scenarios/S4_security_postmortem.md`](scenarios/S4_security_postmortem.md)** | 5-VM 클린 S4(`1,821/1,821` 체크 · 카드 오탐 0건 · `<1s` `990/990` `401` · `inactive→pending→firing` · Egress 차단) 포스트모템 | 보안 · DevSecOps |
| **[`docs/finops_analysis.md`](docs/finops_analysis.md)** | 5,000명(월 110만 건) 5-VM HA 고정비(`$202/월`) 손익분기(`5.10%`) 및 2차원 순절감(`38.3%`) 분석 | FinOps · 플랫폼 기획 |
| **[`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md)** | 당근 SEED v3 정적 시맨틱 토큰(12색 · 7타이포 · 4반경) 및 AI 슬롭 방지 6대 규칙 명세 | 프론트엔드 · 프로덕트 디자인 |
| **[`ai-log.md`](ai-log.md)** | 1파일 1AI 분업, `.claude/settings.json` W14 하네스, **AI 오류 포착·교정 13건** | AI 엔지니어링 검증 |

---

## 5. Known Limitations & Production Upgrade Path (정직한 한계 공개)

포트폴리오와 인프라 보고서의 신뢰성은 "무엇을 구현했는가"만큼 **"어디까지 입증했고 무엇이 잔여 한계인가를 숨기지 않는가"**에서 결정됩니다.

1. **PostgreSQL 비동기 스트리밍 복제(`async`) & 수동 `pg_promote()`**: 5-VM HA에서 `data-core-2` Hot Standby + `psycopg 3` `target_session_attrs=read-write`로 `4s` 승격·`12s` 무재기동 쓰기 복구·`5/5` 카나리 무손실을 실증했지만, 비동기 복제는 Primary 커널 패닉·네트워크 단절 시 미전송 WAL 손실 가능성을 완전히 배제하지 않습니다. 5만 명 상용 전환 시 **Patroni + etcd 자동 승격**과 동기/비동기 RPO 트레이드오프를 적용합니다.
2. **Redis 7 단일 노드(`data-core-1`) & `model-ops-1` 단일 관측 노드**: 학생 8 vCPU 쿼터 한도 내에서 Redis 장애는 `BYPASS 200`(지연 `<= 0.25s`)으로 무중단 우회하고 `model-ops-1`은 실험/관측 호스트로 단일 유지했습니다. 상용 전환 시 Redis Sentinel/Cluster 및 Prometheus/Grafana 이중화가 필요합니다.
3. **Solid Cloud 외부 `443` 단일 포워딩 & Keepalived 선점형 Failback**: CloudStack 학생 쿼터의 단일 Source NAT IP(`10.0.1.105`)는 외부 `443`을 `edge-app-1`에만 정적 포워딩하므로 Keepalived VIP(`.100`) 전환은 내부망 실측이며, 동시 20-VU 드릴에서 VRRP 전환·선점 복귀 순간 in-flight TCP 소켓 `24/905 (2.65%)`이 reset됨을 정직하게 규명했습니다(HTTP `5xx` 0건). 상용 전환 시 `nopreempt` 및 매니지드 **ALB/NLB + HPA**로 대체합니다.
4. **30일 가용성 SLO 미측정 · Alertmanager 미배치 · 정규식 PII 경계**: 110초 k6 무오류(`0/3,556`)와 30일 누적 가용성 목표 `99.5%`(미측정)를 분리하며, Prometheus `FIRING` 경보의 외부 통지(Slack/PagerDuty)는 Alertmanager 연동 영역입니다. 비정형 자연어 문맥 기밀·Base64 우회는 상용 확장 시 Stage 2.5 한국어 NER/DLP 결합이 필요합니다.

---

## 6. 30-Second Local Quickstart

```bash
# 1. 의존성 설치 및 단위·보안·동시성·콘솔 422·SEED Doctor·운영 인사이트 3축·PydanticAI HITL 테스트 (80 passed; CI 실 PG16 2 passed = 82건)
pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python -m pytest -v

# 2. 원클릭 로컬 실행 (Git 제외 .env에 OPENAI_API_KEY/ANTHROPIC_API_KEY 넣으면 실AI 모드, 없으면 자동 Mock 0원 모드)
python scripts/run_live_local.py
# 브라우저에서 http://127.0.0.1:8000/ 접속 -> [게이트웨이 제어] 탭 15초 투어 & [운영 인사이트] 탭 3축 확인!

# 3. 실브라우저 SEED v3 DOM 토큰 감사(<=12색 · <=7타이포 · <=4반경 · 0 CSP 오류) 및 스크린샷 재현
python scripts/audit_seed_design.py

# 4. FinOps 민감도 분석 및 SVG 차트 재실행 (5-VM HA $202/월 기본)
python scripts/analyze_finops.py --baseline evidence/k6_baseline.json --improved evidence/k6_improved.json --out docs/finops_analysis.md --svg docs/diagrams/finops-sensitivity.svg
```

### Solid Cloud 5-VM HA Terraform 배포 (DKU OpenVPN 연결 후)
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
├─ .github/workflows/ci.yml     # Gitleaks · Terraform/TFLint/Blocking Trivy Config/OPA/Promtool · Multi-Stage Image/Trivy · Unit(80) · Real PG16 RBAC & Concurrency(2)
├─ terraform/                   # Solid Cloud CloudStack ~> 0.5.0 5-VM HA 모듈 + cloud-init(00- SSH 하드닝) + UFW
├─ policy/                      # OPA Conftest 화이트리스트 정책(terraform.rego) + 5-VM 정상/위반 픽스처
├─ app/                         # FastAPI Gateway (5단계 파이프라인 + PG16 multi-host read-write + OpsIntelligenceHub 3축 + PydanticAI HITL + SEED v3 Strict-CSP v7 콘솔) & Mock LLM 2종
├─ config/                      # Nginx(TLS/LB) · Keepalived(이중 헬스체크) · Prometheus(13타깃·21규칙 Fast+Slow Burn) · Grafana(5섹션 29패널)
├─ docker-compose*.yml          # 로컬 통합 + 5-VM별(edge / data / data-standby / ops) host-network Compose (CPU/RAM 상한 적용)
├─ scripts/                     # deploy_to_vms.sh · run_solidcloud_all.sh · run_solidcloud_factorial.sh · audit_seed_design.py · backup/restore.sh · build_report_pdf.py · package_submission.ps1
├─ tests/                       # unit(80건: SEED Doctor & Ops Hub 3축 포함) · integration(실 PG16 modelport_app 동시성 2건) · prometheus(promtool 5건) · k6 6종
├─ docs/                        # REPORT.md/pdf · DESIGN_SYSTEM.md · ADR.md · INTERVIEW_FAQ.md · finops_analysis.md · diagrams/(architecture-5vm.svg 등)
├─ scenarios/                   # S1(동시 복합 장애 + PG16 페일오버) · S4(클린 보안 사고) W14 7섹션·원인 3분류 포스트모템
└─ evidence/                    # 5-VM HA 실측 원본 + SEED v3 DOM 감사(seed_design_dom_audit.json) + v1 4-VM 기준선 아카이브(evidence/4vm_baseline_archive/ 12종)
```
