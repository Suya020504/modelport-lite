# ModelPort Lite — 기업 AI 예산 효율화(FinOps) · PII 보안 가드레일 · 고가용성 AX 운영 플랫폼 최종 보고서

> **과목**: 단국대학교 2026학년도 2학기 「인프라 설계 및 구축」 최종 개인 과제  
> **대상 클라우드**: Solid Cloud 2.0 (Apache CloudStack, Zone `DKU`, 학생 쿼터 `6 vCPU / 12 GiB`)  
> **Public GitHub 저장소**: `https://github.com/Suya020504/modelport-lite`  
> **데이터·보안 원칙**: 본 보고서와 코드의 모든 부서·API 키·프롬프트·토큰 단가는 **100% 합성/모의 값**이며, 실제 개인정보·유료 LLM 과금·실제 인증키는 코드·문서·Git 이력·제출 ZIP 어디에도 포함하지 않았습니다.

---

## 요약 및 채점 항목 매핑 (Executive Summary)

| 항목 | 내용 |
|---|---|
| **프로젝트 한 줄 정의** | 전사 생성형 AI 도입 시 발생하는 **예산 폭주(FinOps)·개인정보(PII) 유출·서버/모델 장애**를 5단계 검문소 AI Gateway(OpenAI SSE · PydanticAI HITL 포함)와 Grafana 5섹션 29지표 패널(총 34블록) AX 운영 포털로 통제하고, Solid Cloud 4-VM 3계층 IaC 환경에서 정량 실증하는 플랫폼 |
| **인프라 규모** | 4-VM 3계층 (`Small × 3 + Medium × 1 = 5 vCPU / 10 GiB`), 격리 네트워크 `192.168.10.0/24`, Virtual Router 캠퍼스 NAT `10.0.1.95`, Keepalived 내부 VIP `192.168.10.100` |
| **핵심 우선순위** | **1순위: 보안·규제** (PII 선행 `422` 차단·원문 미저장, 망분리, OPA/Trivy/Gitleaks) · **2순위: 비용 효율(FinOps)** (동시성 안전 예산 예약, Redis 정확 캐시 `$0`, sLLM 폴백) · **보조: 가용성(SLO 99.5%)** |
| **FinOps 경제성 (모의)** | 5,000명·월 110만 건·캐시 적중률 35%·미스 분모 sLLM 15% 가정 시 기준 월 API 비용 `$3,960.00` → 4-VM 인프라 고정비(`$128`) 포함 월 `$2,367.38` (**월 `$1,592.62` / 40.2% 순절감**, 임직원 1인당 월 `$0.473`, 손익분기 `3.23%`) |
| **자동 검증 통과 현황** | GitHub Actions DevSecOps CI **5개 잡 전량 녹색** — **Gitleaks 0 leaks**, **Terraform fmt/validate/tflint v0.54.0/Blocking Trivy Config(`exit-code: 1`) PASS**, **Docker 멀티스테이지 빌드·커밋 SHA 추적·Blocking Trivy Image(`--ignore-unfixed`) PASS**, **OPA 화이트리스트 정상 6/6 + 위반 5/5 차단**, **Promtool 21규칙(Fast+Slow Burn) PASS**, **pytest 73/73(PydanticAI HITL·GPT-6.2-sol Responses·OpenAI SSE 포함) + 실 PostgreSQL 16(`modelport_app` 최소권한) CI 2/2 = 75건 PASS** |
| **Solid Cloud 실측 요약** | **전 항목 실환경 측정 완료 및 `terraform destroy` 정리 완료**: k6 4-VM 기준선 **`28.94 → 32.55 RPS (+12.5%)` · 평균 지연 `-32.2%` · 캐시 적중 `33.67%` · 모의 단가 `-28.6%`**, S1 순차 3중 드릴 내부 Keepalived VIP 전환 **`2초`**, S4 예약 로테이션 후 구 키 **`< 1초`**(`355/355` `401` · PII 원문 `0건`), W14 백업/복원 **설계 크론 `RPO ≤ 15분` / 카나리 실측 `RPO 2초 · DB 복원 RTO 2초`**(변조 `exit 2`), `destroy → apply → /readyz 200` **인프라 재구축 Cold RTO `506초(8분 26초)`** |

| 평가 영역 | 배점 | 본 보고서 장 | 핵심 근거 및 증빙 |
|---|---:|---|---|
| ① 기획·요구사항 | 8 | 1장 | 규모 가정(5,000명/월 110만 건), 우선순위 1·2위, 4대 트레이드오프, 비범위 선언, FR-01~08 |
| ② 인프라 설계 | 20 | 2장 | 4-VM 3계층 아키텍처 SVG(W07 암호화 경계), 5단계 파이프라인 SVG, `ufw` + `network_mode: host`, Keepalived 이중 헬스체크/Nginx HA, Grafana 5섹션 29패널(34블록, W02 RAM·Disk 포함), `docs/ADR.md` |
| ③ 구축·재현성 | 12 | 3장 | CloudStack `~> 0.5.0` 모듈화 IaC, 10/10 실생성, v6 실AI AX 콘솔 로컬 Chrome 검증 캡처 2종, **`destroy→apply→/readyz` Cold RTO `506초` 실증**, W09 멱등성·확장 검증 스크립트 |
| ④ 검증·수치 | 15 | 4장 | `pytest 73 + 실 PG16(modelport_app) CI 2 = 75건 PASS`, PydanticAI HITL·GPT-6.2-sol·SSE 테스트, **k6 `+12.5% RPS / -32.2% avg / 33.67% HIT`**(`MODE=open` 지원), SLI/SLO/SLA·Fast+Slow Burn, **W14 카나리 `RPO 2s / RTO 2s`** |
| ⑤ 보안·DevSecOps | 10 | 5장 | 5계층 심층방어, **W07 암호화 경계 고지**, **Blocking Trivy Config + Image(`--ignore-unfixed`)**, OPA 화이트리스트 `R1~R5` 5/5 차단, Promtool 21규칙, `sshd -T`/`ufw` 4-VM 실측, `THIRD_PARTY.md` |
| ⑥ AI 활용 | 8 | 6장 | 1파일 1AI 분업, `.claude/settings.json` 개발 통제 + `PydanticAI` 런타임 HITL 분리, **실제 AI 오류 포착·교정 및 3-AI 감사 보완 11건** (`ai-log.md`) |
| ⑦ 창의·상용화 | 7 | 7장 | **FinOps 2차원 민감도 SVG 차트(캐시×sLLM)**·손익분기(`3.23%`), 5만 명(10배) 상용 확장 로드맵 및 리스크 완화 |
| ⑧ 시나리오 대응 | 20 | 8장 | 필수 시나리오 2종(**S1 순차 3중 드릴 VIP `2초`** + **S4 예약 로테이션 `< 1초` `401` · PII 원문 0건 · 포트 Egress 차단**) 7섹션 포스트모템 & Grafana 캡처 |
| 가산점: GitHub 공개 | +2 | 부록 | Public 저장소(`Suya020504/modelport-lite`), `Gitleaks` 0 leaks, W01~W14 전체 매핑표, 마스킹된 증빙·문서화 |

#### 공식 과제 목표 (①~⑦) 충족 매트릭스
| 과제 핵심 목표 | 구현 경로 및 핵심 설계 | 검증 근거 | 충족 |
|---|---|---|---|
| **목표 1. 문제 정의·요구사항·트레이드오프** | 5,000명 규모 모델링, 보안>FinOps>가용성 우선순위, 5대 트레이드오프, 비범위 명시 | `REPORT.md` 1장 · `docs/ADR.md` | **충족** |
| **목표 2. 클라우드 3계층 인프라·고가용성 설계** | Solid Cloud 4-VM 3계층(`5C/10G`), `ufw`+`host` 망분리, Keepalived VIP+Nginx L7 LB, W07 암호화 경계 | `docs/diagrams/architecture-4vm.svg` · `REPORT.md` 2장 | **충족** |
| **목표 3. 100% IaC(Terraform)·컨테이너 재현성** | CloudStack `~> 0.5.0` 모듈화, 멀티스테이지 Dockerfile, Compose 자원 상한, `destroy→apply→/readyz` `506s` | `terraform/` · `evidence/terraform_repro_rto.log` | **충족** *(재적용 `plan` 멱등성은 차기 배포 검증 대상 명시)* |
| **목표 4. 관측성·SLI/SLO·부하·DR 정량 검증** | Prometheus 21규칙(Fast+Slow Burn), Grafana 27패널, k6 전후 비교, `backup/restore.sh` RPO/RTO·변조 `exit 2` | `evidence/k6_*.json` · `s1_backup_restore.log` · CI | **충족** |
| **목표 5. 보안·DevSecOps 자동화 (Shift Left)** | 5계층 방어, `00-` SSH 키 전용, Gitleaks·Blocking Trivy Config+Image·OPA R1~R5·Promtool 5잡 CI | `.github/workflows/ci.yml` · `policy/terraform.rego` | **충족** |
| **목표 6. AI 활용 통제 및 검증·교정 역량** | 1파일 1AI 분업, `.claude/settings.json` 3단 하네스 + `PydanticAI` HITL 승인, AI 오류 교정 **11건** | `ai-log.md` · `app/gateway/agent.py` · `REPORT.md` 6장 | **충족** |
| **목표 7. 시나리오(S1·S4) 포스트모템 & 상용화** | S1 순차 3중 드릴 + S4 보안 사고 W14 7섹션 포스트모템, FinOps 2D 민감도 차트, 5만 명 확장 로드맵 | `scenarios/S1·S4` · `diagrams/finops-sensitivity.svg` | **충족** *(S1 동시 피크·S4 경보 기반 자동 폐기는 정직하게 범위 한정)* |

---

## 1. 기획 · 요구사항 (배점 8점)

### 1.1 문제 정의와 프로젝트 목표
기업이 전사에 생성형 AI(상용 대형 LLM 및 사내 경량 sLLM)를 도입할 때, 부서별로 외부 API 키를 개별 발급해 사용하면 세 가지 구조적 운영 문제가 즉시 발생한다.

1. **예산 폭주(FinOps 부재)**: 반복 질의(사내 규정·보고서 템플릿 등)가 매번 고단가 상용 모델로 전송되고, 동시 요청 폭주 시 부서별 월 예산 한도를 초과 결제하는 사고가 발생한다.
2. **개인정보·기밀(PII) 외부 유출**: 임직원이 주민등록번호·전화번호·이메일·카드번호·사내 API 키가 포함된 문서를 프롬프트에 그대로 붙여 넣어 외부 모델이나 사내 캐시·로그에 잔존시키는 규제 위반이 발생한다.
3. **가용성 붕괴와 관측 사각지대**: 단일 게이트웨이 서버 장애나 상용 AI 업스트림의 `503`/지연 장애가 곧바로 전사 업무 중단으로 이어지며, 사고 발생 시 부서별 사용량·차단 이력을 추적할 감사 원장이 부재하다.

**ModelPort Lite**는 이 세 가지 문제를 해결하기 위해 모든 AI 트래픽을 단일 중앙 검문소(AI Gateway)로 경유시키고, Solid Cloud 4-VM 3계층 IaC 인프라 위에서 **보안 차단 → 정확 캐시 → 동시성 안전 예산 선점 → 자동 폴백 → append-only 감사·관제** 전 과정을 정량 수치로 실증하는 AX 운영 플랫폼이다.

### 1.2 타깃 고객과 페르소나
| 페르소나 | 소속/역할 | 핵심 고민 (Pain Point) | ModelPort Lite 제공 가치 |
|---|---|---|---|
| **AX/클라우드 운영자** | 중견·대기업 AX 추진팀, 인프라 운영팀 | 부서별 AI 지출 예측 불가, 서버/모델 장애 시 수동 대응 한계 | 부서 월 예산 강제(`429`), Grafana 5섹션 27패널 AX 관제 포털, VIP·sLLM 자동 복구 |
| **정보보안·DevSecOps 담당자** | 보안팀, 플랫폼 보안 엔지니어 | 프롬프트 내 민감정보 유출, 유출 키 즉각 회수 불가, IaC 설정 실수 | 캐시 선행 PII `422` 차단(원문 미저장), 즉시 키 로테이션(`/rotate`), OPA·Trivy·Gitleaks CI 게이트 |
| **사내 실사용자** | 마케팅·R&D·재무·HR 임직원 (5,000명 가정) | 상용 AI 장애 시 업무 중단, 반복 업무 질의의 잦은 응답 지연 | Edge 2대 이중화 + `frontier` 장애 시 `sllm` 1회 자동 폴백 + 캐시 초고속(`HIT $0`) 응답 |

### 1.3 규모 가정 및 트래픽·비용 산정 근거
| 항목 | 설정 수치 | 산정 근거 및 모델링 기준 |
|---|---:|---|
| 전사 임직원 / 일 활성 사용자(DAU) | **5,000명 / 2,500명 (50%)** | 전사 AX 확산 단계 중견·대기업 기준 |
| 1인당 일 평균 AI 질의 수 | **20회 / 일** | 일 **50,000건**, 월(22영업일) **1,100,000건** |
| 평균 처리량 / 피크 집중(10~15배) | 평시 `1.74~10 RPS` / **목표 피크 `50~150 RPS`** *(기업 모델 목표)* | 출근(09~10시)·보고 마감 집중 모델링 *(4-VM 실습 환경 k6 실측 `32.55 RPS`는 4-VM 기준선이며, 50~150 RPS는 상용 수평 확장 목표치로 분리 표기)* |
| 부서 모델링 / 실습 시드 | 사업모델 10개 부서 / **실습 시드 4개 부서**(`mkt/dev/fin/hr`) | 핵심 시나리오(정상·반복·예산폭주·키유출) 재현을 위해 4개 대표 부서로 시드 구성 |
| 부서 내 반복 질의 비율 | **35%** | 사내 규정·공통 보고서 양식·FAQ 반복 질의 가정 (`0% / 20% / 35% / 50%` 민감도 분석 병행) |
| 모의 토큰 단가 *(합성 단가표)* | Frontier **`$3.00 / 1M`**, sLLM **`$0.40 / 1M`** | 상용 대형 모델 대비 사내 경량 모델 7.5배 단가 격차 모델링 (평균 `1,200 tokens/req`) |
| 동급 4-VM 클라우드 고정비 *(가정)* | **`$128 / 월`** | 상용 클라우드(NCP/AWS) Small×3 + Medium×1 + 80GB SSD 환산치 |

### 1.4 우선순위 및 4대 아키텍처 트레이드오프
본 설계는 **1순위 보안·규제**, **2순위 비용 효율(FinOps)**, **보조 목표 가용성(SLO 99.5%)**으로 우선순위를 명확히 고정했으며, 상충하는 요구사항에 대해 다음 네 가지 트레이드오프를 의도적으로 선택했다.

| 의사결정 축 | 채택한 설계 | 의도적으로 양보한 것 (Trade-off) | 선택 근거 |
|---|---|---|---|
| **보안 vs 응답 지연** | PII 검사·예산 예약을 모델 호출 전 동기 실행(DB 장애 시 Fail-Closed `503`) | 요청당 수 ms 오버헤드 추가, DB 중단 시 호출 차단 | 기밀 유출·무제한 과금 방지가 최우선; 평균 지연은 Redis 캐시 적중(`HIT`)으로 상쇄 |
| **캐시 범위 vs 신뢰성** | `dept:model:policy_ver:sha256` **정확일치 해시 캐시** | 유사 표현에 대한 벡터 시맨틱 캐시 적중 포기 | 벡터 DB 추가 비용·오답 재사용·타 부서 기밀 교차 노출을 원천 차단 |
| **DB 고가용성 vs 4-VM 쿼터** | Edge/App 2대 이중화 + **DB 단일 노드 & W14 정기 `pg_dump` 복원** | PostgreSQL 자동 승격(Patroni) 미포함 (잔여 SPOF 명시) | 학생 쿼터(`6 vCPU / 12 GiB`) 내에서 100% Terraform 재현 및 RPO·RTO 정량 검증에 집중 |
| **오케스트레이션 vs 재현성** | **Terraform(CloudStack) + Docker Compose(`network_mode: host`)** | Kubernetes 오토스케일링(HPA) 제외 | Solid Cloud `securitygroupsenabled=false` 환경에서 `ufw` 망분리 보존 및 `destroy→apply` 재현성 극대화 |
| **다중 서버 분할 vs 운영 복잡도 (W01)** | **4-VM 역할 분리(Edge×2 · Data · Ops)** | VM 간 동-서 네트워크(`ufw`)·시간 동기화·로그 분산 등 운영 복잡도 증가 | 장애 영향 반경(Blast Radius) 축소 — `edge-app-1` 중단 시 `edge-app-2`로 잔여 경로 유지, Edge 장애 중에도 `model-ops-1` 관측 유지 |

### 1.5 검증 범위와 정직한 한계 선언 (Non-Goals)
- **입증하는 범위**: 합성 트래픽·모의 업스트림(`mock-frontier`, `mock-sllm`)·합성 단가표 환경에서의 PII 7종 패턴 차단율, 20스레드 동시성 예산 불변식(`spent + reserved <= monthly_budget_usd`), Redis 프롬프트 캐시 지연/비용 절감 효과, 인프라(VIP)·업스트림(sLLM)·캐시(BYPASS) 3계층 장애 복구, `pg_dump` 백업·복원 RPO/RTO, Terraform IaC 재현성 및 DevSecOps 자동 게이트.
- **주장하지 않는 비범위**: 실제 유료 상용 LLM의 답변 품질·실제 청구 금액, ML/NER 기반 자유 자연어 문맥 PII 완전 탐지, 다중 리전 무중단 DB 고가용성. 실무 대규모 도입 시에는 LiteLLM 등 검증된 프록시 엔진 위에 본 프로젝트의 **FinOps 정책·SLO 알림·OPA DevSecOps 가드레일**을 결합하는 전략을 채택한다.

### 1.6 핵심 기능 요구사항 (FR-01 ~ FR-08)
| ID | 기능명 | 핵심 수락 기준 | 구현 파일 및 자동 검증 |
|---|---|---|---|
| **FR-01** | 부서 API 키 인증 | `X-API-Key` SHA-256 해시 대조(평문 키 DB 미저장), 본문 파싱 전 무효/폐기 키 `401` 반환 | `app/gateway/main.py`, `test_auth_runs_before_body_validation` |
| **FR-02** | 선행·양방향 PII 가드레일 | 길이 상한 선검사(ReDoS 방지) 후 캐시 조회보다 먼저 실행. NFKC/Zero-width 정규화 + 주민번호(하이픈/무하이픈 13자리)·전화·이메일·**Luhn 카드(소수점 배제)**·더미키 `422` 차단(원문 저장 0건) + 업스트림 응답 `redact_pii()` 출력 마스킹 | `app/gateway/pii.py`, `test_pii.py`, `test_redteam_hardening.py` |
| **FR-03** | 부서 격리 Redis 캐시 | `mp:v1:{dept}:{model}:{policy_ver}:{sha256}` TTL 600s(`maxmemory 256mb`, 5,000명 10분 워킹셋 `~4~10MB` 수용), 적중 시 `$0`·`X-ModelPort-Cache: HIT`, 장애 시 5초 서킷브레이커 우회(`<= 0.25s`) | `app/gateway/cache.py`, `test_cache.py`, `test_7_redis_down_graceful_degradation` |
| **FR-04** | 동시성 안전 예산 제어 | `SELECT ... FOR UPDATE` + DB `CHECK(spent + reserved <= monthly_budget_usd)` + **UTC 월 자동 롤오버** + **`budget_reservations` 크래시 TTL 회수기** + **`Idempotency-Key` 이중결제 방지** + **80% Soft-Cap `sllm` 자동 다운그레이드**, DB 장애 시 Fail-Closed(`503`) | `app/gateway/store.py`, `sql/init.sql`, `tests/integration/test_postgres_concurrency.py` |
| **FR-05** | 모의·실 AI 호출·SSE·자동 폴백 | OpenAI `messages[]`/`prompt` + **보안 우선 SSE 스트리밍(`stream=true`)** 지원, `frontier` 장애 시 `sllm` 1회 자동 폴백(`fallback=true`, 캐시 미저장), 양쪽 실패 시 예약금 해제 후 `502`, 예산 초과 정산분은 `modelport_budget_overrun_usd_total` 계측 | `app/gateway/upstream.py`, `app/gateway/main.py`, `test_agent_and_usage.py` |
| **FR-06** | 관리자 운영·키 교체 | `X-Admin-Key` 보호: `/admin/summary`, `/admin/keys/{dept}/rotate`(즉시 폐기 + 선택적 무중단 `grace_seconds`), `/admin/reap-reservations`(만료 예약금 회수), `/admin/upstream-fault`(S1 장애 주입), `/admin/agent/diagnose`·`/decide` (`PydanticAI` HITL) | `app/gateway/main.py`, `app/gateway/agent.py`, `test_agent_and_usage.py` |
| **FR-07** | 운영 콘솔 & AX 포털 | 해시 기반 엄격 CSP 단일 HTML v6 콘솔(`GET /`, 실 AI 응답·SSE 스트리밍·PydanticAI HITL 패널·보안 X-Ray·30셀 매트릭스·ROI 스케일러·15초 투어) + Grafana 5섹션 29지표 패널(총 34블록, W02 RAM·Disk 포함) AX 운영 포털 | `console.html`, `modelport-ax-portal.json`, `test_console_served_with_strict_csp` |
| **FR-08** | W14 백업·복원 자동화 | `backup.sh`(`.sql.gz`/`.sha256`/`.meta` + 테이블 해시, `deploy_to_vms.sh`가 `/etc/cron.d/modelport-backup` 15분 크론 자동 설치) & `restore.sh`(체크섬 선검증·변조 시 `exit 2`·RPO/RTO 자동 계산) | `scripts/backup.sh`, `scripts/restore.sh`, `scripts/deploy_to_vms.sh` |

---

## 2. 인프라 설계 (배점 20점)

### 2.1 Solid Cloud 4-VM 3계층 아키텍처 (`5 vCPU / 10 GiB`)
Solid Cloud 2.0(Apache CloudStack, Zone `DKU`)의 학생 개인 쿼터(`6 vCPU / 12 GiB`) 내에서 고가용성 Edge/App 이중화, Private Data 계층 분리, 관측성 격리(Observability Isolation)를 모두 만족하기 위해 **`Small × 3 + Medium × 1 = 5 vCPU / 10 GiB`** 4-VM 3계층 토폴로지를 설계했다. `1 vCPU / 2 GiB` 여유분을 남겨 재배포·긴급 점검 시 쿼터 경합을 예방한다.

![Solid Cloud 4-VM 3계층 아키텍처](diagrams/architecture-4vm.svg)

| Tier | VM 호스트명 | 오퍼링 (vCPU/RAM) | 고정 사설 IP | 외부 NAT 포트포워딩 | 실행 서비스 스택 |
|---|---|---:|---|---|---|
| **Edge + App #1** | `edge-app-1` | `Small` (1 / 2 GiB) | `192.168.10.10` *(VIP `.100` MASTER)* | `2201→22`, `443→443` | Nginx(TLS 1.2/1.3·L7 LB) + Keepalived(Prio 110) + FastAPI Gateway #1(:8000) + `node_exporter`(:9100) |
| **Edge + App #2** | `edge-app-2` | `Small` (1 / 2 GiB) | `192.168.10.11` *(VIP `.100` BACKUP)* | `2202→22`, `8443→443` | Nginx(TLS 1.2/1.3·L7 LB) + Keepalived(Prio 100) + FastAPI Gateway #2(:8000) + `node_exporter`(:9100) |
| **Private Data** | `data-core-1` | `Small` (1 / 2 GiB) | `192.168.10.20` | `2203→22` (**5432/6379 외부 차단**) | PostgreSQL 16(:5432) + Redis 7(:6379) + `postgres_exporter`(:9187) + `redis_exporter`(:9121) + `node_exporter`(:9100) + 백업 크론 |
| **Model + Ops** | `model-ops-1` | `Medium` (2 / 4 GiB) | `192.168.10.30` | `2204→22`, `3000→3000` | `mock-frontier`(:8001) + `mock-sllm`(:8002) + Prometheus(:9090) + Grafana AX 포털(:3000) + `k6` + `node_exporter`(:9100) |

- **워크로드 기반 VM 사이징 · 컨테이너 자원 상한 (W02 · W10 · W12)**:
  - **VM(게스트 커널 격리) + 컨테이너(호스트 커널 공유) 하이브리드 이유**: 4-VM으로 Edge·Data·Ops 계층의 장애 영향 반경(Blast Radius)과 네트워크 경계를 커널 수준에서 격리하고, 각 VM 내부 서비스는 경량 컨테이너로 패키징해 재현성·비루트(`UID 10001`)·불변 루트 파일시스템(`read_only: true`)을 확보했다.
  - **사양 선택 및 Compose 자원 상한 근거**: `model-ops-1`만 `Medium (2 vCPU / 4 GiB)`을 배정한 이유는 Prometheus TSDB(메모리 상한 `1024M`) + Grafana(`512M`) + Mock LLM 2종(`각 256M`) + `k6` 부하 생성기(`512M`)가 동시 실행되어 CPU·RAM 경합이 집중되기 때문이다. 반면 `edge-app-1/2`는 I/O 바운드 프록시·게이트웨이(`--workers 1`, `cpus: 0.70`, `512M` + Nginx `0.20 / 128M`)이고, `data-core-1`은 PostgreSQL(`shared_buffers=128MB`, `0.50 / 768M`) + Redis(`maxmemory 256mb`, `0.25 / 320M`)로 2 GiB `Small` 한도 내에 여유 있게 수용된다. 전 Compose 파일(`docker-compose*.yml`)에 `deploy.resources.limits`/`reservations`를 명시해 단일 컨테이너 폭주로 인한 호스트 OOM을 방지했다.
  - **OSI / TCP-IP 요청 경로 및 지연 분해 (W01)**: 클라이언트 요청은 **L3/L4**(DKU OpenVPN `10.8.0.0/24` → 캠퍼스 NAT `10.0.1.95` → Virtual Router PF → `192.168.10.10/11`)와 **L5~L7**(TCP 핸드셰이크 → TLS 1.2/1.3 종료 → Nginx HTTP/2 리버스 프록시 → FastAPI 5단계 검문소 → PostgreSQL/Redis/LLM)을 경유한다. 응답 시간은 `DNS → TCP → TLS → TTFB(프록시 대기 + 앱 처리 + 업스트림 대기) → 본문 전송`으로 분해되므로, TTFB 전체를 앱 처리 시간으로 혼동하지 않고 Nginx 액세스 로그의 `rt=$request_time` vs `urt=$upstream_response_time`으로 프록시·백엔드 지연을 분리 진단한다.

### 2.2 네트워크 격리, `ufw` 동-서 방화벽, `network_mode: host` 및 W07 암호화 경계
Solid Cloud 2.0은 **`securitygroupsenabled = false`** 환경이므로, 격리 네트워크(`DefaultIsolatedNetworkOfferingWithSourceNatService`, `192.168.10.0/24`) 내부 VM 간 트래픽을 통제할 유일한 동-서(East-West) 방화벽은 각 VM의 호스트 **`ufw`**이다.

- **네트워크 3요소 분리 명제 (W01 · W03)**:
  1. **포트포워딩(전달 대상 지정) ≠ 방화벽(접근 허용)**: Virtual Router의 포트포워딩 규칙과 Ingress 방화벽은 독립적으로 동작하며, 둘 다 일치해야 패킷이 통과한다.
  2. **SSH 인바운드 성공 ≠ 외부 패키지 저장소(Egress) 통신 성공**, **DNS(`UDP 53`) 해석 성공 ≠ `TCP 80/443` 송신 성공**: 실제 배포 사례 #8에서 `cloud-init`의 `apt`가 Egress `TCP 80/443` 개방 전 실패한 경험으로 이 차이를 실증했다.
  3. **캠퍼스 NAT 주소 표기 및 Bastion 대신 VPN-CIDR SSH 선택 (W03)**: `10.0.1.95`는 공용 인터넷 IP가 아닌 **DKU 캠퍼스/VPN 접근 측 Source NAT 라우터 사설 주소(RFC 1918)**이다. 학생 6 vCPU 쿼터에서 별도 Bastion VM 1대(1 vCPU 소모)를 두는 대신, Virtual Router Ingress와 전 VM `ufw`에서 DKU OpenVPN 대역(`10.8.0.0/24` + 게이트웨이 SNAT `10.0.0.0/24`, `0.0.0.0/0` 금지)과 `Ed25519` 키 전용 인증을 이중 적용해 쿼터를 Edge 이중화에 투자했다.
- **Docker의 `ufw` 우회 방지**: Docker 기본 브리지 포트 게시(`ports: "5432:5432"`)는 `iptables`의 `DOCKER-USER`/`PREROUTING` 체인을 직접 삽입해 호스트 `ufw` 규칙을 우회한다. 이를 원천 차단하기 위해 4-VM용 Compose(`docker-compose.edge.yml`, `data.yml`, `ops.yml`) 전 서비스에 **`network_mode: host`**를 적용하고, PostgreSQL·Redis는 `127.0.0.1`과 `192.168.10.20`에만 바인딩했다.
- **경계(North-South) 최소 개방**: Virtual Router Ingress 방화벽은 DKU OpenVPN 대역(`10.8.0.0/24` + SNAT `10.0.0.0/24`, 실측 `SSH_CLIENT=10.0.0.10`)만 허용하며 `0.0.0.0/0` 개방을 금지한다. Egress 방화벽은 내부 출발지 `192.168.10.0/24`에 대해 **TCP `80`, `443`, UDP `53`, ICMP** 포트 화이트리스트만 허용한다.

| 대상 VM | `ufw` 인바운드 허용 규칙 (기본 정책: `deny incoming`) | 차단/격리 의도 |
|---|---|---|
| `edge-app-1/2` | `22/tcp`(VPN/SNAT/VR `192.168.10.1`), `80/443/tcp`(전체), `8000/tcp`(`.10`, `.11`, `.30`만), `9100/tcp`(`.30`만), VRRP `proto 112`(피어 Edge) | 외부에서 앱 `:8000`·`/metrics` 직접 접근 차단(Nginx `:443`에서 `/metrics`는 `404` 반환) |
| `data-core-1` | `22/tcp`(VPN/SNAT/VR), `5432/tcp` & `6379/tcp`(`.10`, `.11`, `.30`만), `9100/9187/9121/tcp`(`.30`만) | Edge/Ops 외 모든 경로의 DB·Redis·Exporter 접근 원천 차단 |
| `model-ops-1` | `22/tcp`(VPN/SNAT/VR), `3000/tcp`(VPN/SNAT/VR), `8001/8002/tcp`(`.10`, `.11`만), `9090/tcp`(`192.168.10.0/24`) | Mock LLM과 Prometheus는 내부망 전용, Grafana만 VPN 경유 관리 접속 |

#### W07 전송 암호화 경계 (정직 고지 — TLS 종료 지점 vs 내부 평문 구간)
브라우저 주소창의 HTTPS 자물쇠는 **TLS 종료(Termination) 지점인 Nginx까지만** 암호화를 보장하며, 그 뒤의 내부 구간까지 자동으로 암호화하지 않는다(W07 핵심). 본 4-VM 실습 환경의 링크별 암호화 상태를 아래와 같이 투명하게 구분한다.

| 통신 구간 | 프로토콜 / 포트 | 암호화 상태 | 보안 보완 수단 및 상용 전환 계획 |
|---|---|:-:|---|
| **Client ↔ Nginx (`edge-app-1/2`)** | HTTPS (TLS 1.2/1.3, `:443/:8443`) | **🔒 암호화** | 자체서명 SAN 인증서(`gen-selfsigned.sh`), `ssl_session_tickets off` *(상용: 사내 CA/ACME + HSTS)* |
| **관리자 PC ↔ 4-VM SSH** | SSH (`:2201~2204`) | **🔒 암호화** | Ed25519 키 전용, `PermitRootLogin no`, VPN CIDR 한정 |
| **Nginx → FastAPI Gateway** | HTTP (`:8000`) | **🔓 내부 평문** | 동일 격리망 `192.168.10.0/24` + `ufw` 피어 Edge/`.30` 한정 *(상용: 로컬 loopback 또는 내부 mTLS)* |
| **Gateway → PostgreSQL / Redis** | TCP (`:5432` / `:6379`) | **🔓 비TLS** | 격리망 + `ufw` + PG `scram-sha-256` / Redis `requirepass` *(상용: `sslmode=verify-full` + Redis TLS)* |
| **Gateway → Mock LLM / Prometheus** | HTTP (`:8001/:8002`, `:9090`) | **🔓 내부 평문** | 격리망 + `ufw` + `/metrics` Nginx `404` 차단 *(상용: 실 외부 LLM HTTPS + mTLS)* |
| **관리자 VPN PC → Grafana** | HTTP (`:3000`) | **🔓 평문(VPN 터널 내)** | OpenVPN 터널·VR Ingress·`ufw` 제한 + 로그인 필수 *(상용: Nginx `:443` TLS 리버스 프록시 뒤에 배치)* |

### 2.3 고정 5단계 검문소 요청 파이프라인 (`POST /v1/chat/completions`)
모든 AI 요청은 순서가 고정된 5단계 검문소를 통과하며, 각 단계의 장애 모드(Fail-Closed vs Graceful Degradation)를 보안과 가용성 우선순위에 따라 다르게 설계했다.

![ModelPort Lite 5단계 검문소 파이프라인](diagrams/pipeline-5step.svg)

1. **1단계 — 부서 API 키 인증 (`401`)**: 요청 헤더 `X-API-Key`의 SHA-256 해시를 PostgreSQL `api_keys`(`is_active = true`)와 대조한다. FastAPI 본문 JSON 검증보다 먼저 인증을 수행해 무효 키의 리소스 남용을 차단한다.
2. **2단계 — PII 정규식 가드레일 (`422`, 캐시 선행)**: 캐시 조회보다 **반드시 선행**한다. NFKC 정규화 및 Zero-width 문자 제거 후 7종 패턴(주민번호·휴대전화·이메일·16자리 카드번호·`sk-`/`AKIA`/`mp_` 키)을 탐지한다. 적발 시 원문 프롬프트를 **DB·Redis·로그 어디에도 저장하지 않고** `{dept_id, pii_type, timestamp}`만 감사 테이블에 기록한 뒤 `422`를 반환한다.
3. **3단계 — 부서 격리 Redis 정확 캐시 (`HIT $0` / 장애 시 `BYPASS`, W05 핵심 설계)**: 캐시 키 `mp:v1:{dept_id}:{model}:{policy_ver}:{sha256(norm_prompt)}`로 부서·모델·정책버전을 완벽히 격리한다.
   - **Nginx 웹 캐시(`proxy_cache`)를 의도적으로 배제한 이유 (W05)**: 앞단 Nginx에서 HTTP 응답을 캐싱하면 **Step 1(부서 키 인증)·Step 2(선행 PII 차단)·부서 격리**가 모두 우회되어 타 부서 기밀이나 폐기 키 호출에 응답이 유출될 치명적 위험이 있다. 따라서 웹 계층 캐시 대신 FastAPI 내부의 **Redis 데이터 캐시**만 채택했다.
   - **Cache HIT 시 생략되는 정확한 하위 단계**: `X-ModelPort-Cache: HIT`가 적중하면 Step 1(인증)·Step 2(PII)는 유지한 채 **Step 4(PostgreSQL `FOR UPDATE` 행잠금 예산 예약)**와 **Step 5(업스트림 LLM `350±50ms` 호출 및 정산)**가 완전히 생략되어 모의 비용 `$0`·단일 응답 지연 `~360ms(MISS) → ~10ms(HIT)`로 단축된다. Redis 장애 시에는 5초 서킷브레이커가 열려 요청당 `0.25s` 이내로 우회(`BYPASS`)한다.
4. **4단계 — PostgreSQL 동시성 안전 예산 예약 (`429` / DB 장애 시 Fail-Closed `503`)**: 모델 호출 전 최대 예상 비용(`(prompt_tokens + 256) × unit_price`)을 `SELECT ... FOR UPDATE` 행 잠금 트랜잭션으로 선점한다. `spent_usd + reserved_usd + this_reserve > monthly_budget_usd`이면 즉시 `429`로 차단하며, DB 스키마 수준의 `CHECK (spent_usd + reserved_usd <= monthly_budget_usd)` 제약으로 이중 방어한다. DB 장애 시에는 무제한 미청구 호출을 막기 위해 **Fail-Closed(`503`)**로 동작한다.
5. **5단계 — 업스트림 호출 · 자동 폴백 · 정산 (`200` / `502`)**: 기본 `mock-frontier`(타임아웃 `1.5s`) 호출이 `503` 또는 타임아웃으로 실패하면 저비용 `mock-sllm`으로 **1회 자동 폴백**(`X-ModelPort-Fallback: true`, 폴백 응답은 캐시 오염 방지를 위해 Redis에 저장하지 않음)한다. 응답 완료 시 실제 토큰 비용으로 정산(`reserved_usd` 해제, `spent_usd` 가산)하고 append-only `audit_logs`에 기록한다. 양쪽 모델이 모두 실패하면 예약금을 즉시 해제하고 `502`를 반환한다.

### 2.4 고가용성(HA) · L7 Nginx 라우팅 · W11/W12 Kubernetes 개념 대응 · 관측성 격리
- **Keepalived VRRP + Nginx L7 LB (및 VIP vs 백엔드 구분 · 외부 포트 제약 명시, W03 · W04)**: `edge-app-1`(`MASTER`, 우선순위 110)과 `edge-app-2`(`BACKUP`, 100)가 내부 VIP `192.168.10.100`을 공유한다. 레드팀 보완을 통해 `chk_modelport` 스크립트가 **로컬 Nginx(`127.0.0.1/healthz`)와 로컬 FastAPI Gateway(`127.0.0.1:8000/healthz`) 양쪽 모두**를 점검하도록 강화했고, Nginx는 `upstream modelport_gateways`에 `max_fails=2 fail_timeout=5s`와 `proxy_next_upstream error timeout http_502 http_503`을 적용한다.
  - **VIP 소유 서버(`ip -4 addr`) vs 실제 응답 백엔드(`X-ModelPort-Node`) 구분 (W03)**: VIP를 소유한 Edge의 Nginx가 `upstream`으로 양쪽 `:8000` 게이트웨이에 라운드로빈 분산하므로, **`X-ModelPort-Node` 헤더는 VIP 소유 노드가 아니라 실제 요청을 처리한 백엔드 `:8000` 노드**를 가리킨다.
  - **Stateless App ↔ Shared Data SPOF 관계 (W04)**: `edge-app-1/2`는 인증·예산·캐시 상태를 로컬 메모리에 두지 않는 **완전 무상태(Stateless)**로 설계해 어느 노드로 분산돼도 동일하게 동작한다. 그 대가로 상태를 집약한 `data-core-1`(PostgreSQL)이 잔여 단일 장애점(SPOF)이 되며, 이를 Fail-Closed(`503`) + W14 백업/복원(§4.4) 및 상용 Patroni 로드맵(§7.2)으로 통제한다.
  - *(정직한 인프라 제약: Solid Cloud 2.0 단일 Source NAT IP는 외부 `443`을 `edge-app-1`에만 정적 포워딩할 수 있으므로 외부 VPN 경로는 `443`/`8443`으로 분리했고, Keepalived VIP `2초` 자동 전환은 내부망 VIP(`.100`) 기준 실측이다 — 상용 전환 시 매니지드 ALB/NLB로 대체, `docs/ADR.md` ADR-004 참조.)*
- **Nginx L7 리버스 프록시 경로 분기 · 헤더 · 타임아웃 · POST 중복 방지 (`config/nginx/nginx.conf`, W04 · W07)**:
  - L4(TCP) 대비 **L7(HTTP) 리버스 프록시**를 선택한 이유는 경로별 정책(`/metrics` 외부 `404` 차단, `/admin/` 엄격 속도 제한 `5r/s` vs `/v1/` `100r/s`, 보안 응답 헤더 주입, `X-Request-ID` 추적)을 단일 엣지에서 강제하기 위함이다.
  - `Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto`, `X-Request-ID` 헤더를 전달하며(클라이언트 스푸핑 방지를 위해 앱은 신뢰 프록시 경계 내부에서만 사용), 타임아웃은 최악 폴백 예산(`frontier 1.5s + sllm 3.0s + DB`)을 수용하는 `connect 2s / send 10s / read 10s`로 설정했다. 또한 `proxy_next_upstream`의 기본 정책상 비멱등 `POST`는 첫 백엔드에 이미 전달된 경우 재전송하지 않으며, 앱 계층 `Idempotency-Key`(`409`/`422`)와 결합해 이중 과금을 이중 봉쇄한다.

| Nginx 경로 (`:80` / `:443`) | 동작 및 속도 제한 | 설계 목적 |
|---|---|---|
| `:80 = /healthz` | `proxy_pass http://modelport_gateways/healthz` (`access_log off`) | Keepalived `vrrp_script` 생존 확인 |
| `:80 = /nginx_status` | `stub_status` (`allow 127.0.0.1; deny all;`) | 로컬 Nginx 연결 수 관측 (외부 차단) |
| `:80 /` | `301 https://$host$request_uri` (`$server_name` 미사용) | W07 표준 HTTPS 강제 리다이렉트 |
| `:443 = /metrics` | `return 404;` | Prometheus 메트릭 외부 노출 차단 (`:8000` 내부 스크랩 전용) |
| `:443 /admin/` | `limit_req zone=mp_admin (5r/s, burst=10)` → Gateway | 관리자 API 브루트포스 방어 |
| `:443 /` | `limit_req zone=mp_api (100r/s, burst=200)` → Gateway | `/v1/*` AI 요청 및 엄격 CSP AX 콘솔 서빙 |

- **W11 · W12 Kubernetes 핵심 개념 대응표 *(※ 본 4-VM 프로젝트에는 K8s 미배포 — 설계 대응 및 상용 이전 매핑)***:
  `/healthz`는 의도적으로 PostgreSQL·Redis를 검사하지 않아 캐시 장애가 Keepalived VIP 강등이나 정상 컨테이너 연쇄 재시작으로 번지지 않게 분리했다. 본 4-VM Compose 구성은 W11·W12 Kubernetes 표준 개념과 아래와 같이 1:1 대응된다.

| 현재 4-VM / Compose 구현 | Kubernetes(W11·W12) 대응 개념 | 핵심 설계 의미 및 보안 주의점 |
|---|---|---|
| `GET /healthz` (DB/Redis 미검사) | **`livenessProbe`** | 프로세스 정지 여부만 판정 → 장애 시 재시작 유발(의존성 포함 시 연쇄 장애 위험) |
| `GET /readyz` (PG·Redis 상태 포함) | **`readinessProbe`** | 트래픽 투입 준비 여부 판정 → 의존성 불능 시 콘솔 헬스 스트립 및 관제 경보 연동 |
| Nginx `upstream` + Keepalived VIP `.100` | **`Service` + `Ingress`** | 단일 가상 진입점 뒤로 무상태 백엔드 파드/노드 분산 |
| `restart: unless-stopped` | **`restartPolicy: Always`** | 비정상 종료 시 자동 복구 |
| `config/env.example` 일반 설정(`POLICY_VER` 등) | **`ConfigMap`** | 이미지 재빌드 없이 런타임 설정 주입 |
| `.env` 비밀번호·API 키 (`chmod 600`) | **`Secret` *(⚠ 주의)*** | **K8s `Secret`의 `base64`는 인코딩일 뿐 암호화가 아니다.** 반드시 etcd 암호화(EncryptionConfiguration)·RBAC·외부 Vault/KMS와 병행해야 한다(W12 핵심). |
| `docker-compose*.yml` `deploy.resources.limits/reservations` | **`resources.requests` / `limits`** | 컨테이너별 CPU·메모리 상한 강제 → 단일 서비스 폭주·OOM 전파 방지 |
| CI `org.opencontainers.image.revision=${{ github.sha }}` | **GitOps 불변 이미지 태그 추적** | 실행 중 이미지가 정확히 어느 커밋·코드에서 빌드됐는지 즉시 역추적 |
| 정적 Edge 2대 (`edge-app-1/2`) | **`HPA` (수평 자동 확장)** | 상용 확장 시 CPU 70% · `/v1/*` RPS · `p95 > 400ms` 지표 기반으로 Edge 파드 자동 증설 |

- **관측성 격리 및 Grafana AX 운영 포털**: Prometheus(`:9090`)와 Grafana(`:3000`)를 별도 VM(`model-ops-1`)에 배치해 Edge 노드 장애(S1) 중에도 실시간 메트릭 수집과 경보 발화가 끊기지 않는다. Prometheus에는 W13 표준 **21개 레코딩·알림 규칙**(`config/prometheus/alerts.yml`, Fast 14.4x `page` + Slow 6x `ticket`, 분모 0 방지 `or vector(0)` 보강 및 CI `promtool` 자동 검증)을 적용했고, Grafana는 프로비저닝 JSON(`modelport-ax-portal.json`)으로 **5개 섹션 Row + 29개 지표 패널(총 34블록, W02 RAM·Disk I/O 및 Slow Burn 6h 곡선 포함)**을 자동 배포한다.

---

## 3. 구축 · 재현성 (배점 12점)

### 3.1 100% Terraform CloudStack IaC 구조
과제 채점 기준(웹 콘솔 수동 생성 불인정, Terraform 미사용 시 ③ 0점)을 100% 준수하기 위해 네트워크·방화벽·포트포워딩·Egress·4-VM·`cloud-init` 보안 초기화 전체를 코드로 선언했다.

```text
terraform/
├─ provider.tf             # cloudstack/cloudstack ~> 0.5.0, Terraform >= 1.5.0
├─ .terraform.lock.hcl     # windows_amd64 + linux_amd64 다중 플랫폼 잠금
├─ variables.tf            # 민감 키 sensitive=true, 고정 사설 IP 및 쿼터 변수 분리
├─ terraform.tfvars.example# 실제 값 제외 샘플 (terraform.tfvars는 .gitignore + .claude/settings.json 차단)
├─ data.tf                 # Zone(DKU), ^Ubuntu_24.04$ 앵커, Small/Medium, Source NAT 우회 조회
├─ network.tf              # Isolated Network(192.168.10.0/24), VPN-only Ingress, Port Forward, Whitelist Egress
├─ main.tf                 # 재사용 modules/vm 호출 (edge_app × 2, data_core × 1, model_ops × 1)
├─ outputs.tf              # source_nat_ip, vip_address, VM 사설 IP, SSH/HTTPS/Grafana 접속 명령 자동 출력
├─ modules/vm/             # expunge=true, root_disk_size=20GB, cloud-init user_data 주입
└─ templates/cloud-init.tftpl # Docker 설치, Keepalived(edge), keepalived_script 계정, 99-hardening sshd, ufw 규칙
```

- **Solid Cloud 수업 규격 · W08/W09/W10 표준 준수**:
  - `expunge = true`를 모든 VM에 강제해 `terraform destroy` 시 휴지통(Destroyed) 상태의 쿼터 누수를 원천 차단했다(OPA `R3a`로 자동 검증).
  - **OpenSSH First-Match-Wins 교정 (W08)**: OpenSSH `sshd_config`는 먼저 매칭된 설정이 우선하므로, 3-AI 감사 후 `/etc/ssh/sshd_config.d/00-modelport-hardening.conf`(사전순으로 `50-cloud-init.conf`보다 앞섬)로 보강하고 `sshd -T`로 `permitrootlogin no`, `passwordauthentication no`, `pubkeyauthentication yes` 유효값을 직접 검증했다.
  - **Terraform State · 원격 백엔드 · 잠금 트레이드오프 (W09)**: 본 과제는 단일 운영자(1인 개인 과제) 환경이므로 로컬 상태 파일(`terraform.tfstate`)을 사용하되 `.gitignore`, `.claude/settings.json`, `package_submission.ps1`으로 저장소·제출물 유출을 원천 봉쇄했다. 로컬 State는 **팀 동시 `apply` 충돌(잠금 부재)·파일 분실·민감값 평문 잔존** 위험이 있으므로, 팀·상용 운영 시에는 상태 잠금(State Locking)과 저장 암호화를 지원하는 원격 백엔드(S3 + Lockfile/DynamoDB 또는 PostgreSQL `pg` 백엔드)로 전환하는 것이 필수이다.
  - **멀티스테이지 Docker 빌드 · 레이어 캐시 · 커밋 추적성 (W10 · W12)**: `app/gateway/Dockerfile`과 `app/mock_llm/Dockerfile` 모두 `builder`(가상환경 `/opt/venv` 의존성 선설치) → `runtime`(`python:3.12-slim` + `apt-get upgrade` 보안 패치 + `/opt/venv` 복사 + `USER 10001:10001`) 2단계 멀티스테이지 구조와 `LABEL org.opencontainers.image.revision="${GIT_SHA}"`를 적용해, 소스 코드만 변경 시 의존성 레이어를 재사용하고 CI에서 이미지 취약점(`trivy image --ignore-unfixed`)과 커밋 추적성을 자동 검증한다.
  - `windows_amd64`(로컬 Windows 11 실행)와 `linux_amd64`(GitHub Actions CI 검증) 양쪽 체크섬을 `.terraform.lock.hcl`에 동시 잠금했다.

### 3.2 Solid Cloud 4-VM 실배포 현황 (`terraform apply` 10/10 성공)
`Terraform v1.17.2`로 Solid Cloud 2.0(`https://dku.kloud.zone/client/api`)에 직접 `terraform plan -out="tf.plan"` 및 `terraform apply`를 실행하여 **10개 CloudStack 리소스 전량 생성 완료**를 확인했다.

| 구분 | Terraform 리소스 주소 | 실생성 결과 (Solid Cloud Zone `DKU`) | 생성 소요 |
|---|---|---|---:|
| 격리 네트워크 | `cloudstack_network.modelport` | `mp-32227609-net` (`192.168.10.0/24`) | ~2s |
| Source NAT IP | `data.cloudstack_ipaddress.source_nat` | 가상 라우터 공인(캠퍼스) IP **`10.0.1.95`** 자동 조회 | 즉시 |
| Edge/App VM #1 | `module.edge_app.cloudstack_instance.this[0]` | `edge-app-1-mp-32227609` (`Small`, `192.168.10.10`) | 46s |
| Edge/App VM #2 | `module.edge_app.cloudstack_instance.this[1]` | `edge-app-2-mp-32227609` (`Small`, `192.168.10.11`) | 56s |
| Data Core VM | `module.data_core.cloudstack_instance.this[0]` | `data-core-1-mp-32227609` (`Small`, `192.168.10.20`) | 56s |
| Model Ops VM | `module.model_ops.cloudstack_instance.this[0]` | `model-ops-1-mp-32227609` (`Medium`, `192.168.10.30`) | 56s |
| 경계 방화벽·포워딩 | `cloudstack_firewall.ingress_admin_ssh`, `ingress_https_portal`, `cloudstack_port_forward.*` (3종) | VPN `10.8.0.0/24` + `10.0.0.0/24` 한정 `2201~2204`, `443`, `8443`, `3000` (DB/Redis 미개방) | ~4s |
| 아웃바운드 통제 | `cloudstack_egress_firewall.egress_restricted` | 출발지 `192.168.10.0/24` → TCP `80/443`, UDP `53`, ICMP 한정 | 6s |

### 3.3 서비스 배포 자동화, W02 4단계 웹 진단 절차 및 AX 운영 콘솔 UI 실증
Terraform 완료 후 DKU OpenVPN(`10.8.0.0/24`)이 연결된 상태에서 단일 명령 `./scripts/run_solidcloud_all.sh ~/.ssh/modelport_ed25519`을 실행하면 ① 4-VM `cloud-init`/`sshd -T`/`ufw` 감사, ② 일회성 합성 비밀번호 자동 생성 및 `deploy_to_vms.sh` 배포(자체서명 SAN TLS 인증서·host Compose·Keepalived 기동), ③ 스모크 점검, ④ k6 Baseline vs Improved + FinOps 분석, ⑤ S1 순차 3중 장애, ⑥ S4 보안 사고, ⑦ W14 백업·복원 RPO/RTO 검증까지 일괄 수행된다.

- **W02 표준 4단계 웹 장애 진단 체크리스트 (실배포 및 장애 시 적용 순서)**:
  1. **1단계 — 프로세스 실행 확인**: `docker compose -f docker-compose.edge.yml ps` 및 `systemctl status keepalived`로 컨테이너·데몬 생존 여부 확인.
  2. **2단계 — 리슨 포트·바인딩 주소 확인**: `ss -tlnp | grep -E '80|443|8000|5432|6379'`로 `127.0.0.1` 전용인지 사설 IP(`192.168.10.20`)·`0.0.0.0`에 바인딩되었는지 확인.
  3. **3단계 — VM 내부 로컬 HTTP 응답 확인**: `curl -sf http://127.0.0.1:8000/readyz` 및 `curl -skI https://127.0.0.1/healthz`로 앱·Nginx 자체 정상 여부 격리 판별.
  4. **4단계 — VPN 클라이언트 PC 원격 응답 확인**: `curl -skI https://10.0.1.95/healthz`로 Virtual Router 포트포워딩·Ingress 방화벽·`ufw` 구간 이상 여부 최종 확인.

아래는 레드팀 UX/보안 개편과 실 LLM·에이전트 통합을 완료한 `app/gateway/static/console.html`(v6)을 **로컬 FastAPI(`gpt-6.2-sol` ↔ `claude-haiku-5-5` · 로컬 TTL 캐시 · `PydanticAI` `OpenAIResponsesModel`) + Chrome Playwright 실구동 환경**에서 검증한 화면 캡처이다. 해시 기반 엄격 CSP(`default-src 'none'`, 외부 CDN·인라인 `style` 속성 **0건**, CSP·콘솔 오류 **0건**) 아래에서 `/readyz` 실시간 헬스 스트립, **실 `gpt-6.2-sol` 답변·SSE 스트리밍(`stream=true`)**, **중복 질문 `HIT $0` Before/After 비교 카드**, **실시간 보안 X-Ray(전각 우회 감지)**, **30셀 동시성 레이스 매트릭스**, **`PydanticAI` HITL AIOps SRE 에이전트(`openai-responses:gpt-6.2-sol` 3도구 실호출)**, **기업 규모(`1× / 10만 / 100만 콜`) ROI 환산기**가 정상 동작함을 확인했다. *(※ Solid Cloud 4-VM은 실측 완료 후 비용·쿼터 정리 원칙에 따라 `terraform destroy` 완료되었으므로 본 v6 UI 캡처는 로컬 실구동 검증 증빙임을 명시한다.)*

![ModelPort Lite v6 AX 운영 콘솔 로컬 실구동 화면 (Studio Light — 실 gpt-6.2-sol 응답 · SSE 스트리밍 · Cache HIT $0 · 실시간 보안 X-Ray · 30셀 매트릭스 · PydanticAI SRE 진단)](../evidence/console_paper_report.png)

![ModelPort Lite v6 AX 운영 콘솔 로컬 실구동 화면 (True Obsidian Dark — 동일 검증 세션)](../evidence/console_graphite_live.png)

### 3.4 `terraform destroy → terraform apply` 완전 재현성 실측 (W09 기준)
실제 Solid Cloud 2.0 환경에서 기존 10개 리소스를 전량 삭제한 뒤 `terraform apply` → 4-VM `cloud-init status --wait` → `scripts/deploy_to_vms.sh` → `/readyz 200` 복구 → 최종 `terraform destroy` 정리까지 전 과정을 무개입으로 실측했다(`evidence/terraform_repro_rto.log`, `2026-12-08T15:48:54Z ~ 15:58:34Z`).

| 단계 | 실행 명령 | 실측 시간 | 검증 확인 항목 |
|---|---|---:|---|
| 1. 전체 삭제 (`expunge`) | `terraform destroy -auto-approve` | **`38s`** | 10/10 리소스 제거(`VM 4대 16s + 네트워크 6s`), `expunge=true`로 Solid Cloud 쿼터 `0 vCPU / 0 GiB` 즉시 회수 |
| 2. 전체 재생성 | `terraform apply -auto-approve` | **`85s`** *(1분 25초)* | 신규 네트워크(`94db4fbb-...`), 동일 고정 사설 IP(`.10/.11/.20/.30`) 및 10/10 리소스 오류 없이 1회 재생성 |
| 3. 부팅·초기화 완료 | 4-VM `cloud-init status --wait` | **`262s`** *(4분 22초)* | **4/4 VM 모두 `status: done` + `Docker 29.1.3`** · `sshd` 키 전용(`PasswordAuthentication no`) · `ufw active` 완료 |
| 4. 서비스 배포·준비 | `scripts/deploy_to_vms.sh` → `/readyz 200` | **`159s`** *(2분 39초)* | `edge-app-1`/`edge-app-2` `/readyz 200` (`postgres: ok, redis: ok`), Keepalived VIP `.100`, Grafana `11.2.0 ok` |
| **합계 (인프라 Cold RTO)** | `apply` 개시 ~ 전 계층 `/readyz 200` 복구 *(데이터 복원 별도)* | **`506s` (8분 26초)** | 증빙 로그: `evidence/terraform_repro_rto.log` *(신규 DB 복원 RTO `2초`는 §4.4 별도 실측)* |
| 5. 최종 자원 정리 | 실측 종료 후 `terraform destroy -auto-approve` | **`36s`** | 10/10 삭제·`expunge` 완료 (`#공지사항 11/25` 미사용 VM 정리 원칙 준수, 잔여 자원 0개) |

> **W09 재구축(506s) vs 선언적 멱등성(`plan -detailed-exitcode`) 구분**: 위 `506초`는 빈 상태에서의 전체 인프라 재구축(Cold Rebuild) 실측이며, Terraform 선언적 멱등성 검증(`apply` 직후 `terraform plan -detailed-exitcode` 종료코드 `0` / `No changes.`)과는 별개 지표이다. 이를 단일 명령으로 재현할 수 있도록 `scripts/verify_terraform_idempotence.sh`(`plan -detailed-exitcode` + `edge_app_ips` 2→3 `count` 확장 `1 to add` 사전 검증)를 구현했으며, 현재 Solid Cloud VM은 미사용 자원 정리 원칙에 따라 `destroy` 완료되었으므로 차기 실배포 시 실행 대상임을 명시한다.

---

## 4. 검증 · 수치 (배점 15점)

### 4.1 단위 · 동시성 · 보안 · PydanticAI HITL 자동 테스트 (`pytest 73 + 실 PG16(modelport_app) CI 2 = 75건 PASS`)
로컬 환경(Windows Python 3.13) 및 GitHub Actions CI(Ubuntu Python 3.12 + `postgres:16-alpine` 서비스 컨테이너 + `02-app-role.sh` 최소권한 `modelport_app` 부트스트랩) 양쪽에서 **73개 단위·하드닝·에이전트·GPT-6·SSE 테스트와 2개 실 PostgreSQL 16 동시성·RBAC 통합 테스트(총 75건)** 전량 통과를 검증했다.

| 테스트 스위트 | 건수 | 핵심 검증 내용 | 실행 결과 |
|---|---:|---|---|
| `tests/unit/test_pii.py` | 18 | 합성 주민번호·전화·이메일·카드·`sk-`/`AKIA`/`mp_` 키 + 전각·Zero-width 우회 12종 `422` 탐지 및 정상 문장 6종 오탐 0건 | **18 / 18 PASS** |
| `tests/unit/test_pipeline.py` | 24 | 정상 `200`, 캐시 `HIT $0`, 타 부서 `MISS` 격리, PII 7종 원문 DB/Redis 미저장, **20스레드 동시성 Barrier 예산 불변식**, `frontier 503`/타임아웃 1회 폴백, 양쪽 장애 `502` 예약 해제, Redis 다운 우회, 키 교체 `401→200`, DB 다운 Fail-Closed `503`, 엄격 CSP 콘솔 | **24 / 24 PASS** |
| `tests/unit/test_redteam_hardening.py` | 13 | **Luhn(15/16자리) + 소수점 배제**, 혼합 구분자·유니코드 하이픈(`U+2010`)·`+82` 국제번호 차단, 출력 PII 마스킹 + `X-ModelPort-Output-Redacted: true`, OpenAI `messages[]`, **원자적 `Idempotency-Key` (`409` 경합 / `422` 페이로드 불일치)**, **월 예산 UTC 자동 롤오버**, **TTL 회수 후 지연 정산 이중차감 방지**, **80% Soft-Cap `sllm` 다운그레이드**, **`grace_seconds` 무중단 키 교체**, ReDoS 선검사 | **13 / 13 PASS** |
| `tests/unit/test_mock_llm.py` | 4 | 결정적 응답(프롬프트 미에코), 런타임 `force_503` 토글, fault 토큰 보호, `FAIL_RATE=1` | **4 / 4 PASS** |
| `tests/unit/test_cache.py` | 3 | 부서·모델·정책 키 격리, **실제 닫힌 포트 Redis Fail-Fast(`<= 0.25s`)**, 서킷브레이커 복구 | **3 / 3 PASS** |
| `tests/unit/test_store.py` | 3 | PostgreSQL 불능 시 Fail-Closed, 정산/해제 불변식 유지, **`audit_logs` 스키마에 프롬프트 원문 컬럼 부재** | **3 / 3 PASS** |
| `tests/unit/test_agent_and_usage.py` | 8 | **오픈소스 `PydanticAI` HITL SRE 에이전트**(`@agent.tool` 읽기 3종 · `requires_approval=True` 정지→승인 실행 / 거부 취소 · `UsageLimits`), **`GET /v1/usage/me` 팀 셀프 사용량 & OpenAI SDK `Bearer` 호환**, **OpenAI → Anthropic Claude 크로스벤더 자동 폴백 + `genai-prices` 단가 정산**, **OpenAI GPT-6(`gpt-6.2-sol`) `max_completion_tokens` + `OpenAIResponsesModel`(`reasoning_effort="low"`) + 보안 우선 OpenAI SSE `stream=true` 계약 검증** | **8 / 8 PASS** |
| `tests/integration/test_postgres_concurrency.py` | 2 | **GitHub Actions 실 `postgres:16-alpine` + `modelport_app` 최소권한 환경**: 20스레드 `FOR UPDATE` Barrier + `DELETE audit_logs` 거부(append-only 실증) + 월 롤오버 + 회수 후 지연 정산 안전성 + 원자적 멱등성 + 유예 키 교체 | **2 / 2 PASS (CI PG16)** |
| **정적·컨테이너 공급망 사전 검증** | 6종 | **Blocking Trivy Config (`terraform/`·`app/`·`docker-compose.yml`)**, **Docker 멀티스테이지 빌드 + OCI SHA 추적 + Blocking `trivy image --ignore-unfixed`**, **CI `promtool check/test rules`(21 rules, 5 unit cases PASS)**, `nginx -t`(**OK**), `pglast`(**SQL OK**), `OPA Conftest`(화이트리스트 **6/6 + 5/5**) | **전 항목 PASS** |

### 4.2 SLI / SLO / SLA 정의, 다중 창 번레이트 및 W06 관측성 구조 (W06 · W13 표준)
- **SLI · SLO · SLA 공식 구분 (W13)**:
  - **SLI (지표)**: 실제 관측한 서비스 수준 — 본 게이트웨이 `/v1/*`의 비-5xx 응답 비율(가용성) 및 `histogram_quantile(0.95)` 응답 지연. (`422` PII 차단과 `429` 예산 차단은 정상 정책 집행이므로 오류 분자에서 제외하고 `5xx`인 `502`/`503`만 실패로 산정한다.)
  - **SLO (내부 목표)**: 30일 기준 **가용성 `99.5%`**(에러버짓 `0.5%` = 월 216분) 및 **p95 지연 `<= 500ms`**.
  - **SLA (외부 약속/계약)**: 고객과 맺는 법적·금전적 보상 약속 — 본 실습 프로젝트는 외부 상용 계약이 아니며, 사내 AX 플랫폼 전환 시 SLO(99.5%)보다 완화된 **내부 목표 SLA 예시 `99.0%`**(버퍼 0.5%p)를 두는 것이 SRE 원칙이다.
- **Prometheus Pull · `PENDING` vs `FIRING` · Alertmanager 분리 고지 (W06)**:
  - Prometheus(`:9090`)는 15초 주기로 `node_exporter`, `postgres_exporter`, `redis_exporter`, `gateway(:8000/metrics)`를 **Pull(스크랩)**하며, **`up{job="node"} == 1`은 호스트 생존만 의미할 뿐 앱 정상과 다르므로** `up{job="modelport-gateway"} == 0`을 별도 경보로 분리했다. 카운터에는 `rate()`를, 지연 분포에는 `le` 버킷 누적 합산 후 `histogram_quantile()`을 적용한다.
  - 모든 경보는 조건이 만족되자마자 발화하지 않고 `for:` 지속시간 동안 **`PENDING`** 상태를 거친 뒤 충족 시 **`FIRING`**으로 전이된다(`tests/prometheus/alerts_test.yml`에서 `2m PENDING` vs `12m FIRING`, Slow Burn `10m PENDING` vs `390m FIRING`을 `promtool test`로 단위 증명).
  - **정직한 범위 고지 (`FIRING` ≠ 외부 통지)**: `config/prometheus/prometheus.yml`에 **Alertmanager는 미배치 상태**이므로, 본 구현의 경보는 Prometheus `/alerts`의 `FIRING` 상태와 Grafana 시각화까지이며, 실제 Slack/PagerDuty/이메일 발송은 Alertmanager 연동 영역이다. 아울러 이상 발견은 Prometheus **지표(Metric)**로, 세부 원인 규명은 Nginx `access.log`(`rid=`/`urt=`)·Gateway 로그·PostgreSQL `audit_logs` **로그(Log)**로 분리한다.

| SLI / SLO 지표 | 목표치 | PromQL 정의 (`config/prometheus/alerts.yml`) | 알림 등급 및 발화 조건 |
|---|---|---|---|
| **가용성 Fast Burn** | **99.5%** *(버짓 0.5%)* | `modelport:sli_error_ratio:rate15m > (14.4 * 0.005)` AND `rate5m > 0.072` | **`page` (빠른 소진 14.4×)**: `error > 7.2%`, `for: 1m` (`ModelPortAvailabilityBurnRateHigh`) |
| **가용성 Slow Burn** | **99.5%** *(버짓 0.5%)* | `modelport:sli_error_ratio:rate6h > (6 * 0.005)` AND `rate30m > 0.030` | **`ticket` (느린 소진 6×)**: `error > 3.0%`, `for: 15m` (`ModelPortAvailabilityBurnRateSlow`) |
| **응답 지연 SLO** | **p95 <= 500ms** *(캐시 <= 100ms)* | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{path="/v1/chat/completions"}[5m])))` | `ticket`: `p95 > 0.5s`, `for: 3m` |
| **예산·가용성 보호** | 미청구 호출 0건, 노드 다운 감지 | `up{job="modelport-gateway"} == 0` / `increase(modelport_db_errors_total{stage=~"auth\|reserve"}[5m]) > 0` | `page`: `for: 1m` (`ModelPortGatewayDown`, `ModelPortDBFailClosed`) |
| **보안(S4) 경보** | PII 유출 0건, 유출 키 탐지 | `sum by (dept) (increase(modelport_pii_blocked_total[5m])) > 10` / `increase(modelport_auth_failures_total[5m]) > 20` | `page`(`ModelPortPIIBlockSpike`) / `ticket`(`ModelPortAuthFailureSpike`), `for: 1m` |
| **FinOps·우회 경보** | 예산 90% 예고, Redis 우회 감지 | `modelport_dept_budget_ratio > 0.9` / `increase(modelport_redis_errors_total[5m]) > 0` / `increase(modelport_fallback_total[5m]) > 5` | `ticket`: 예산 예고 `5m`, Redis 우회 `1m`, 폴백 급증 `2m` |

### 4.3 k6 단계 부하 및 병목 개선 전후 실측 비교 (`10 → 30 → 60 VU`)
`tests/load/k6_load.js`(`MODE=full`, `1m50s`, `REPEAT_RATIO=0.35`, `model=frontier`, `mkt/dev/fin` 분산)를 `model-ops-1`에서 내부 Keepalived VIP(`https://192.168.10.100`)로 실행해 **Baseline(단일 앱 + `CACHE_ENABLED=false`)**과 **Improved(이중화 2앱 + `CACHE_ENABLED=true`)**의 처리량·지연·비용 변화를 동일 트래픽으로 실측했다(`evidence/k6_baseline.json`, `evidence/k6_improved.json`, `docs/finops_analysis.md`).

| 측정 지표 | Baseline (App 1대 · 캐시 OFF) | Improved (Nginx LB · App 2대 · Redis ON) | 변화량 / 개선 효과 |
|---|---:|---:|---:|
| 총 처리 요청 수 (`http_reqs`) | `3,208` | **`3,594`** | **`+12.0%`** (+386건) |
| 초당 처리량 (`RPS`) | `28.94 req/s` | **`32.55 req/s`** | **`+12.5%`** (피크 `> 50 req/s` 50:50 분산) |
| 평균 응답 지연 (`avg`) | `379.48 ms` | **`257.35 ms`** | **`-32.2%`** (`-122.13 ms` 대폭 단축) |
| 응답 지연 `p50 / p95 / p99` | `378.91 / 424.87 / 439.00 ms` | **`354.20 / 423.66 / 433.20 ms`** | SLO `p95 < 500ms` **PASS** |
| 비정상 오류율 (`non-200`) | `0.00%` (429/5xx 0건) | **`0.00%`** (429/5xx 0건) | SLO `99.5%` **PASS** (`100.00%`) |
| 실제 캐시 적중률 (`Cache: HIT`) | `0.00%` (`OFF`) | **`33.67%`** | 목표 반복률 `35%`와 일치 |
| 요청당 평균 모의 비용 (`USD/req`) | `$0.000238` | **`$0.000170`** | **`-28.6%`** 모의 비용 즉시 절감 |

> **병목 및 분위수(Tail Latency) · Closed-Model 공학 분석**: Improved 구성에서 평균 지연(`avg`)은 **`-32.2%`** 급감하고 요청당 모의 비용은 **`-28.6%`** 절감되었으나, `p95`는 `424.87ms → 423.66ms`로 유사하게 유지되었다. 이는 반복률 35% 트래픽에서 나머지 **66.33%의 고유 질의(Cache MISS)**가 여전히 `mock-frontier`(인위 지연 `350±50ms`)를 거치므로 95번째 백분위수가 항상 MISS 구간에 위치하기 때문이다. 또한 `ramping-vus`는 고정 VU가 응답을 받자마자 다음 요청을 보내는 **Closed-Model** 부하이므로 평균 지연 감소가 곧 처리량 증가(`+12.5%`)로 이어졌으며, 절대 포화점(knee point) 측정에는 `constant-arrival-rate`(Open-Model)가 병행되어야 함을 명시한다. 한편 Grafana **노드별 처리량 패널**에서 Baseline 피크(`00:36`)는 `edge-app-1` 단독(`~45 req/s`)으로 몰렸으나, Improved 피크(`00:38`)는 양 노드가 **50:50(`각 ~25 req/s`)** 균등 분산됨을 실증했다.

![Grafana 5섹션 27패널 AX 운영 포털 실측 화면 — 가용성 SLI 100.00% · p95 380.9ms · Baseline(단일) vs Improved(2노드 50:50 LB 분산) 피크 비교](../evidence/grafana_ax_portal_overview.png)

> *(캡처 시점 각주: 위 실측 화면은 k6 완료 후 S4 공격 구간 진입 시점에 촬영되어 5분 이동창 `캐시 적중률 (5m)`이 `0.0%`로 내려온 상태이며, `에러버짓 번레이트` 패널의 `No data`는 `5xx=0`일 때 분자가 빈 시리즈가 되던 현상으로 레드팀 후속 보강에서 `or vector(0)`을 반영 완료했다. k6 실행 구간의 실측 캐시 적중률 `33.67%`는 `evidence/k6_improved.json`에 원본 보존되어 있다.)*

### 4.4 PostgreSQL 백업 · 복원 실측 (W14 RPO / RTO 및 변조 차단 검증)
`scripts/backup.sh`는 `pg_dump --no-owner --format=plain | gzip -9`로 일관성 스냅샷을 생성하고 테이블별 행 수와 바이트 정렬 `sha256` 내용 해시를 `.sql.gz`/`.sha256`/`.meta`로 기록한다. `scripts/restore.sh`는 DB를 건드리기 전에 `sha256sum -c`·`gzip -t`를 선검증해 변조 아티팩트를 **`exit 2`**로 즉시 거부하며, 복원 후 `COPY ... TO STDOUT | LC_ALL=C sort | sha256sum` 해시를 100% 대조한다.

| 검증 항목 | 목표 / 기대 동작 | Solid Cloud 실측 결과 (`evidence/s1_backup_restore.log`) |
|---|---|---|
| 백업 아티팩트 생성 (`backup.sh`) | `.sql.gz` + `.sha256` + `.meta` (`chmod 600`) | **`modelport-20261208T154038Z.sql.gz` (`263,499 B`)**, `api_keys:5, audit_logs:7100, departments:4` |
| 실측 `RPO` (`T0 - backup_utc`, 마지막 복원 시점 → 장애 시점) | **설계 크론 RPO `<= 15분`** (`/etc/cron.d/modelport-backup` 자동 설치) | **카나리 실측 `2초` (`15:40:40Z - 15:40:38Z`)** — 백업 직후 삽입한 카나리 1행만 제외됨 확인 *(실운영 최악 RPO는 15분 크론 주기 기준)* |
| 실측 `RTO` (`T1 - T0`, 장애 시점 → DB 복원 완료) | `<= 5분` 이내 신규 DB 복원·검증 완료 | **DB 단독 복원 `2초` (`15:40:42Z - 15:40:40Z`)** *(※ 인프라 전체 재구축 `506초`와 분리 계측)* |
| 테이블 행 수 & 내용 해시 대조 | 3개 테이블 행 수·SHA-256 해시 100% `OK` | **`api_keys` (5/5 `532b1bbc68be`), `audit_logs` (7100/7100 `82bb89e71cb0`), `departments` (4/4 `cd5112d433a4`) — `PASS`** |
| 부정 테스트 (덤프 6바이트 변조) | `CHECKSUM MISMATCH` 출력 후 **`exit 2`** | **`CHECKSUM MISMATCH — backup is corrupt or tampered; aborting` → `tamper_exit_code=2` (PASS)** |

---

## 5. 보안 · DevSecOps (배점 10점)

### 5.1 5계층 심층 방어 (Defense in Depth)
| 계층 | 보안 통제 메커니즘 | 구현 위치 |
|---|---|---|
| **1. 경계 네트워크** | Virtual Router Ingress VPN(`10.8.0.0/24`) 한정, `5432/6379` 외부 포워딩 금지, Egress `80/443/53/ICMP` 화이트리스트 | `terraform/network.tf` |
| **2. 호스트 & 동-서망** | 전 VM `ufw` 기본 거부 + `network_mode: host`(Docker 우회 차단), `00-modelport-hardening.conf`(OpenSSH first-match-wins) 키 전용·Root 차단 | `terraform/templates/cloud-init.tftpl`, `docker-compose.*.yml` |
| **3. L7 엣지(Nginx)** | TLS 1.2/1.3, `server_tokens off`, `client_max_body_size 64k`, `limit_req`(`mp_api` 100r/s, `mp_admin` 5r/s), `/metrics` 외부 `404`, 보안 응답 헤더(`nosniff`, `DENY`, `no-referrer`) | `config/nginx/nginx.conf` |
| **4. 애플리케이션·컨테이너** | SHA-256 키 인증, 선행 PII 7종 차단(원문 미저장), 해시 기반 엄격 CSP 콘솔(인라인 `style` 0건), 멀티스테이지 빌드 + 비루트 `USER 10001:10001`, `read_only`, `cap_drop: ALL`, `no-new-privileges`, Compose 자원 상한 | `app/gateway/*`, `app/gateway/Dockerfile`, `docker-compose*.yml` |
| **5. 데이터·감사 원장** | PostgreSQL `scram-sha-256`, `log_statement=none`, 최소 권한 **`modelport_app`**(`audit_logs` `INSERT/SELECT` 전용 — `UPDATE/DELETE` 불가) 및 **`modelport_monitor`**(`pg_monitor` 읽기 전용), Redis `requirepass` + `FLUSHALL`/`CONFIG` 비활성화 | `docker-compose.data.yml`, `app/gateway/sql/02-app-role.sh` |

- **W07 SSH 키 배치·파일 권한 & W08 책임 공유 모델 · Shift Left**:
  - **SSH 키/비밀 파일 권한 (W07)**: 공개키만 VM의 `~/.ssh/authorized_keys` (`chmod 600`, 디렉터리 `~/.ssh` `700`)에 `cloud-init`으로 주입하고, 개인키(`~/.ssh/modelport_ed25519`, `chmod 600`)는 운영자 로컬 PC에만 보관하며 VM·Git·ZIP 어디에도 복사하지 않는다. 서버 `.env`·TLS 개인키(`modelport.key`)·백업 아카이브는 모두 `umask 077` / `chmod 600`으로 제한했다.
  - **IaaS 책임 공유 모델 & Shift Left (W08)**: Solid Cloud(IaaS)는 물리 서버·하이퍼바이저·가상 라우터 가용성을 책임지고, **사용자(본 설계)는 게스트 OS 패치·`sshd`·`ufw`·Terraform 네트워크 정책·컨테이너 이미지·앱 보안·DB 백업**을 책임진다. 이 사용자 책임 영역의 오류를 배포 **이전** 단계로 앞당겨(Shift Left) 매 커밋마다 CI에서 자동 차단한다.

### 5.2 DevSecOps CI 파이프라인 (5개 잡) 및 정적 분석 개선 전후 비교
모든 코드 푸시와 PR마다 GitHub Actions(`.github/workflows/ci.yml`)가 **5개 독립 잡**(시크릿 스캔 · Terraform/TFLint/Blocking Trivy Config/OPA/Promtool · **Docker 멀티스테이지 빌드/커밋 SHA 추적/Blocking Trivy Image** · SQLite 단위/하드닝 테스트 · **실 PostgreSQL 16 `modelport_app` 동시성·RBAC 테스트**)을 자동 실행하며, 실제 인프라 변경(`terraform apply`)은 사람이 `plan` 결과를 검토한 뒤 OpenVPN 환경에서 수동 승인 실행하는 원칙을 지킨다.

![DevSecOps CI/CD 및 AIOps 흐름](diagrams/devsecops-cicd.svg)

| CI 잡 / 보안 게이트 | 도구 및 버전 | 실행 결과 |
|---|---|---|
| **1. 시크릿 스캔** | `gitleaks/gitleaks-action@v2` (`fetch-depth: 0`) | **PASS** — 전체 Git 이력 `no leaks found` (SARIF 업로드) |
| **2. IaC · 설정 · 정책 · 알림** | `Terraform 1.9.8` · `TFLint v0.54.0` · **Blocking `trivy config` (`v0.35.0`, `exit-code: "1"`)** · `OPA Conftest v0.56.0` · `Promtool v2.55.1` | **PASS** — `fmt/validate/tflint` 0건 · `terraform/`·`app/`·`docker-compose.yml` HIGH/CRITICAL 0건 · OPA 화이트리스트 정상 6/6 + 위반 5/5 차단 · Promtool 21규칙 5/5 단위 테스트 PASS |
| **3. 컨테이너 공급망 & 이미지 스캔** | **멀티스테이지 `docker build --build-arg GIT_SHA=${{ github.sha }}`** + **Blocking `trivy image` (`ignore-unfixed: true`, `exit-code: "1"`)** | **PASS** — `gateway`·`mock-llm` OCI 커밋 SHA 라벨 일치 검증 + 수정 버전이 존재하는 CRITICAL/HIGH 취약점 **0건(차단형)** |
| **4. 단위 · 하드닝 · HITL · GPT-6 · SSE** | `pytest 9.2.0` (Python 3.12, Ubuntu) | **PASS** — **73 passed, 0 failed** |
| **5. 실 PostgreSQL 16 동시성·RBAC** | `postgres:16-alpine` + `02-app-role.sh`(`modelport_app`) | **PASS** — **2 passed** (`FOR UPDATE` 20스레드 · `DELETE audit_logs` 거부 · 월 롤오버 · 회수 후 지연 정산 · 원자적 멱등성 · 유예 키 교체) |

#### DevSecOps · 정적 보안 분석 초기 약점 → 교정 전후 비교표 (Shift Left 실증)
| 점검 항목 | 1차 구현 시 발견된 약점 (Before) | 교정 조치 (After) | 최종 검증 |
|---|---|---|---|
| **Trivy IaC/이미지 스캔** | `exit-code: "0"` 비차단 경고 모드; 최초 `trivy image` 도입 시(CI `#48252534092`) 베이스 이미지 `setuptools 70.3.0`에서 **`CVE-2025-47273` (HIGH, Path Traversal, 수정버전 `78.1.1`)** 실탐지·차단됨 | `terraform`·`app`·`docker-compose.yml` 및 멀티스테이지 이미지(`scanners: vuln --ignore-unfixed`) 전량 `exit-code: "1"` 차단 + 런타임 `apt-get upgrade` & **빌드 전용 `pip`/`setuptools`/`wheel`/`ensurepip` 제거(공격 표면 축소)** | **Before 1 HIGH → After 0 CRITICAL/HIGH (CI 5잡 GREEN)** |
| **OPA 정책 (`terraform.rego`)** | SSH만 블랙리스트 검사 → 비인가 포트(`8000/9090`)·Egress 우회 가능 | `R1`(전 포트 `0.0.0.0/0` 금지)·`R2`(`{22,443,3000}` 화이트리스트)·`R5`(Egress `80/443/53` 화이트리스트) 강화 | 정상 6/6 PASS · 위반 5/5 차단 |
| **컨테이너 격리·자원 상한** | 단일 스테이지 Dockerfile, Compose `deploy.resources.limits` 부재 | `builder→runtime` 멀티스테이지 + `USER 10001` + `read_only` + `cap_drop: ALL` + 전 Compose CPU/RAM 상한 | CI 빌드·Trivy Image PASS |
| **호스트 SSH / UFW** | `99-modelport-hardening.conf`(first-match-wins 위험), `ufw 22/3000 Anywhere` | **`00-modelport-hardening.conf`**(사전순 최우선) + `ufw` VPN/SNAT/VR CIDR 한정 | `sshd -T` 3종 실측 + IaC 반영 |
| **Gitleaks & 제출 ZIP** | 테스트 더미 키 문자열·메트릭 help 문구 오탐, ZIP 시크릿 정규식 미비 | 테스트 키 런타임 조립 전환 + `package_submission.ps1` 실키 정규식(`sk-proj-`/`sk-ant-` 포함) 자동 감사 | `Gitleaks 0 leaks` · `Sec Audit: PASS` |

> **증빙 투명성 고지**: `evidence/vm_hardening_ufw_sshd.log`와 `evidence/grafana_ax_portal_overview.png`는 Solid Cloud 4-VM `terraform destroy` 이전에 실환경에서 직접 채집한 원본 아티팩트입니다. `vm_hardening_ufw_sshd.log`에 기록된 초기 `model-ops-1 cloud-init status: error`는 사례 #8의 Egress 대기 루프 교정 후 `evidence/terraform_repro_rto.log`에서 **4/4 VM `status: done`**으로 완전 해소되었습니다. 이후 레드팀·수업 감사에서 보강한 항목(`00-` SSH 파일명, `ufw` CIDR 축소, Compose 자원 상한, 멀티스테이지 이미지, Slow Burn 규칙, `02-app-role.sh` 최소권한)은 모두 코드·IaC·GitHub Actions 5잡 CI에서 자동 검증되었으며, 실환경 4-VM은 미사용 자원 정리 원칙에 따라 재기동하지 않았음을 투명하게 명시합니다.

### 5.3 OPA Conftest 화이트리스트 정책 규칙(`policy/terraform.rego`) 및 위반 차단 로그
| 규칙 ID | 정책 내용 | 의도적 위반 픽스처(`violation_plan.json`) 실제 CI 차단 출력 |
|---|---|---|
| **R1** | 포트 무관 모든 `cloudstack_firewall`의 `0.0.0.0/0` 개방 금지 | `FAIL` — `POLICY VIOLATION [R1]: Firewall cloudstack_firewall.bad_ssh exposes ingress to 0.0.0.0/0 (ports: ["2201-2204"]). Restrict to VPN CIDRs.` |
| **R2** | 외부 포트포워딩 허용 내부 포트 화이트리스트 `{22, 443, 3000}` (DB/Redis/내부앱 차단) | `FAIL` — `POLICY VIOLATION [R2]: Port forward cloudstack_port_forward.bad_db exposes unapproved private port 5432 (allowed: 22, 443, 3000).` |
| **R3a** | 모든 CloudStack VM에 `expunge = true` 강제 (쿼터 누수 방지) | `FAIL` — `POLICY VIOLATION [R3a]: Instance module.data_core.cloudstack_instance.this[0] must set expunge = true to release Solid Cloud quota cleanly.` |
| **R3b** | 루트 디스크 `root_disk_size <= 40 GB` 제한 | `FAIL` — `POLICY VIOLATION [R3b]: Instance module.data_core.cloudstack_instance.this[0] root_disk_size (100 GB) exceeds 40 GB safety cap.` |
| **R4** | 계획된 VM 총 개수 `<= 5대` 학생 쿼터 안전 상한 | `valid_plan.json` 4대 통과 (`PASS`) |
| **R5** | Egress `protocol="all"` 금지 + TCP `{80,443,53}` · UDP `{53}` 화이트리스트 | `FAIL` — `POLICY VIOLATION [R5]: Egress firewall cloudstack_egress_firewall.bad_egress allows protocol 'all' (must whitelist 80/443/53/ICMP).` |

### 5.4 시크릿 격리 및 오픈소스 라이선스 관리
- **4중 시크릿 유출 차단**: ① `.gitignore`(`terraform.tfvars`, `*.tfstate*`, `.env*`, `*.pem`, `*.key`, `*.sqlite3`), ② `.claude/settings.json` `deny` 규칙으로 AI 에이전트의 민감 파일 읽기 자체 차단, ③ GitHub Actions `Gitleaks` 커밋 전수 스캔(`0 leaks`), ④ `scripts/package_submission.ps1`의 ZIP 압축 직전 금지 파일·시크릿 정규식 자동 감사.
- **라이선스·출처 고지**: `THIRD_PARTY.md`에 모든 Python 패키지(17종), 컨테이너 이미지(8종, `docker-compose.*.yml` 핀 버전 100% 일치), IaC/보안 도구(7종)의 버전·라이선스·공식 업스트림 URL과 수업 참고 레포(`dku-infra-course/lab1`) 출처를 명시했다.

---

## 6. AI 활용 (배점 8점)

### 6.1 멀티 AI 역할 분담(1파일 1AI 원칙)과 W14 AIOps 하네스
AI에게 코드를 무분별하게 위임하지 않고, **사전 설계 지침서(`SPEC.md`, `CLAUDE.md`, `AGENTS.md`)**와 **권한 하네스(`.claude/settings.json`)**를 먼저 구축한 뒤 파일 소유권을 엄격히 분리했다.

| 주체 | 담당 영역 (허용) | 금지 영역 |
|---|---|---|
| **Gemini** *(총괄·IaC·QA)* | 안내서·교안 분석, `SPEC.md`/`CLAUDE.md`/`.claude/settings.json`, `terraform/`, `policy/`, `.github/workflows/ci.yml`, `scripts/analyze_finops.py`, 교차 검수 | `app/`, `config/`, `tests/` 임의 수정 금지 |
| **Claude Opus 5.5** *(주 구현)* | `app/gateway/`, `app/mock_llm/`, `config/`(Nginx·Keepalived·Prometheus·Grafana), `docker-compose*.yml`, `scripts/backup.sh`·`restore.sh`, `tests/` | `terraform/`, `policy/`, `.github/` 직접 수정 금지 |
| **Codex / GPT** *(리서치·검증·반박)* | 초기 기획 현실성 심사, 강의 자료 정리, 동시성 예산 예약 및 CSP DOM 점검(`style` 속성 0건 제안), 슬랙 공지 교차 확인 | 프로덕션 코드 임의 덮어쓰기 금지 |
| **학생 본인** *(최종 책임·실측)* | 주제·스코프·트레이드오프 최종 결정, Solid Cloud API 키 관리, `terraform apply/destroy`·VPN 실측 실행 및 최종 검수 | 실제 키·개인정보 AI 대화창 입력 금지 |

- **개발 도구 통제 vs 런타임 AIOps 승인 게이트 분리 (W08 AI 6대 가드레일 · W14)**:
  개발 시점의 로컬 CLI 권한 제한과 운영 시점의 런타임 에이전트 승인 통제는 서로 다른 계층의 보안 통제이며, 본 프로젝트는 두 계층을 명확히 분리해 각각 강제한다.
  1. **개발 시점 CLI 하네스 (`.claude/settings.json`)**: `deny`로 `terraform.tfvars`, `tf.plan`, `tfplan.json`, `**/*.tfstate*`, `.env`, `*.pem`, `*.key` 읽기 및 `terraform destroy`/`rm -rf`를 원천 차단하고, `ask`로 `terraform apply`/`git push`를 사람 승인에 묶으며, `allow`로 `fmt/validate/plan/pytest/trivy/conftest/gitleaks` 읽기 검증만 자동 허용한다.
  2. **런타임 AIOps SRE 에이전트 (`app/gateway/agent.py`, `pydantic-ai-slim==2.79.0`)**: 읽기 전용 관측 도구 3종(`inspect_cluster_health`, `inspect_finops_ledger`, `inspect_security_signals`)은 자율 실행하되, 상태 변경 도구 3종(`reap_expired_reservations`, `rotate_compromised_api_key`, `recover_upstream_fault`)은 프레임워크 레벨 **`@agent.tool(requires_approval=True)`**(`DeferredToolRequests` / `DeferredToolResults`)와 **`UsageLimits(request_limit=5, tool_calls_limit=8, total_tokens_limit=6000)`**로 묶어 운영자 명시 승인 없이는 단 한 건의 변경도 실행되지 않게 강제한다.

### 6.2 AI 결과물 검증 절차 및 실제 AI 오류 포착·교정 사례 (총 11건)
모든 AI 산출물은 ① 과제 안내서·W01~W14 교안 원문 대조 → ② 자동 게이트(`pytest`, Blocking `trivy config/image`, `gitleaks`, `promtool`, `nginx -t`, `conftest`) → ③ Solid Cloud 실환경 검증 및 **3개 독립 벤더 AI(Google Gemini Pro · Anthropic Claude · OpenAI GPT-6.2-sol) 교차 감사**로 검증했으며, 그 과정에서 **AI가 실제로 틀렸거나 누락했던 11건의 약점**을 포착·교정했다(`ai-log.md` 전문 수록).

| # | 단계 | AI의 잘못된 제안/코드 | 포착 방법 | 원인 분석 및 교정 조치 |
|---|---|---|---|---|
| **1** | 기획 심사 | D-7 일정 지연 시 *"Solid Cloud 웹 콘솔에서 직접 VM을 만들고 실패 원인만 적으라"* 제안 | 과제 안내서 PDF 3·7쪽 원문 대조 | 콘솔 수동 자원은 불인정(③ 0점). 즉시 폐기하고 W09 공식 `cloudstack ~> 0.5.0` + `expunge=true` 100% IaC로 고정 |
| **2** | 교차 코드 리뷰 | `cloud-init.tftpl`에 `ufw allow ... port 80/tcp` 비표준 문법 작성 및 `keepalived_script` 계정 누락 | `keepalived.conf.tmpl`과 교차 대조 | `set -euo pipefail`로 부팅 시 방화벽 설정이 중단될 치명적 버그. `port 80 proto tcp` 수정 + 시스템 계정 생성 추가 |
| **3** | 단위 테스트 | `redis-py 8.x` 기본 재시도 설정으로 Redis 중단 시 요청당 **7.6초 지연** 발생(SLO 붕괴) | 닫힌 포트 실측 테스트(`test_real_redis_client_fails_fast`) | `Retry(NoBackoff(), 0)` + 짧은 소켓 타임아웃 + 5초 서킷브레이커로 우회 지연 **`<= 0.25초`**로 단축 |
| **4** | 보안·테스트 | ① SQLite 동시성 테스트 플래키 건수 단정, ② 메트릭 help 문구가 `gitleaks` 오탐 유발 | 반복 `pytest` 및 `gitleaks 8.30.1` 직접 스캔 | ① 20스레드 Barrier **예산 불변식 검증**으로 재설계, ② 테스트 더미 키 런타임 조립 전환으로 `gitleaks` **0 findings** |
| **5** | GitHub CI | `.github/workflows/ci.yml`에 삭제된 구버전 `aquasecurity/trivy-action@0.28.0` 핀 지정 | 푸시 직후 `gh run watch` 실패 로그 + `gh api` 릴리스 조회 | 업스트림 공식 현행 태그 **`v0.35.0`**으로 교체 후 CI 전 잡 녹색 통과 확인 |
| **6** | Solid Cloud 실배포 | `cloudstack_egress_firewall`에 AWS 관성으로 `cidr_list = ["0.0.0.0/0"]` 지정 및 VR 구현 전 생성 경합(`API error 530`) | Solid Cloud `terraform apply` 실오류 분석 | CloudStack Egress `cidr_list`는 **내부 출발지 대역(`192.168.10.0/24`)** + VM 모듈 `depends_on` 추가 후 6초 만에 10/10 생성 성공 |
| **7** | 실환경 VPN 접속 | 교안 본문(`10.8.0.0/24`)만 반영해 Ingress를 제한했으나 DKU OpenVPN 게이트웨이 SNAT(`10.0.0.10`) 트래픽이 드롭되어 SSH 타임아웃 | `ping 10.0.0.1`·W01 25쪽 캡처 대조·VM 내 `$SSH_CLIENT` 실측 | `vpn_nat_cidr = "10.0.0.0/24"` 추가(`["10.8.0.0/24", "10.0.0.0/24"]`, `0.0.0.0/0` 미개방 · OPA R1 통과)로 4-VM Ed25519 SSH 확보 |
| **8** | 실배포·재현 테스트 | ① Egress 개방 전 `cloud-init` `apt` 실패, ② `%{ endfor ~}` 개행 삭제로 `usermod`가 `apt` 인자에 합쳐짐, ③ Docker 29.1.3 공유 태그 병렬 빌드 충돌 | `/var/log/cloud-init-output.log` 및 `destroy→apply` 실측 | ① Egress `curl` 대기 + `${join(" ", extra_packages)}`, ② `build mock-frontier && up -d --no-build`로 교정 → **4/4 `done`, Cold RTO `506s`** |
| **9** | UX 콘솔 포팅 | 초기 프로토타입이 Tailwind CDN·Google Fonts·인라인 `style`을 사용해 해시 기반 엄격 CSP(`default-src 'none'`) 위반 | Chrome Playwright 콘솔 감사 및 `test_console_served_with_strict_csp` | 외부 CDN 100% 제거, 순수 CSS/SVG 전환으로 **인라인 `style` 0건 · CSP 오류 0건** 확보 |
| **10** | 3-AI 레드팀 감사 | ① `budget_month` 미롤오버·고아 `reserved_usd` 누수, ② `s4_attack.js` `Math.random()` 소수점 카드 오탐(`card 140건`), ③ Trivy `exit-code:0` 비차단·OPA 우회·UFW `22/3000 Anywhere`, ④ 콘솔 시나리오04 `#dept` 납치·키입력 폴링 폭주 | 3개 독립 AI(SRE/DevSecOps · 빅테크 면접관 Claude · UX/QA) 교차 레드팀 심사 | ① 월 롤오버+TTL 회수기+`Idempotency-Key`+실 PG16 CI 추가, ② Luhn+소수점 배제+출력 PII 마스킹, ③ Blocking Trivy+OPA 화이트리스트+Promtool+UFW CIDR 제한, ④ v5 X-Ray·30셀 매트릭스·ROI 스케일러 완성 |
| **11** | 3-AI 수업·루브릭 정합성 감사 & GPT-6 업그레이드 | ① OpenSSH `99-modelport-hardening.conf`는 first-match-wins 규칙상 `50-cloud-init.conf` 뒤에 위치, ② `gpt-6.2-sol` 추론 모델의 `reasoning_tokens` 소진(`len=0`) 및 Chat Completions 툴콜 거부(`ModelRequestRejectedError`), ③ Compose 자원 상한·멀티스테이지 빌드·Slow Burn·W07 암호화 경계·FinOps 차트 누락 및 S1/S4 과장 표현("외부 프로브"·"무중단") | Google Gemini Pro(W01~W08) · Anthropic Claude(W09~W14) · OpenAI `gpt-6.2-sol`(루브릭/기획안) 3벤더 교차 감사 + 실 API/에이전트 호출 검증 | ① **`00-modelport-hardening.conf`** 교정, ② `upstream.py` `reasoning_effort="low"` + `agent.py` GPT-5/6 자동 **`OpenAIResponsesModel`** 전환(실 툴콜 검증), ③ 멀티스테이지+`trivy image`(`CVE-2025-47273` 제거) 5잡 CI·전 Compose 자원 상한·Slow Burn `6×`·W07 경계 도식·FinOps 2D SVG 차트·S1/S4 정직 표현 교정 완료 |

---

## 7. 창의 · 상용화 · FinOps 경제성 (배점 7점)

### 7.1 FinOps 월간·사용자당 비용 및 손익분기 민감도 분석
단순히 "캐시를 쓰면 빨라진다"에 그치지 않고, **4-VM 인프라 고정비(`$128/월`)를 투자했을 때 어느 캐시 적중률부터 순절감(ROI 양전환)이 발생하는지**를 수학적 민감도 모델(`scripts/analyze_finops.py`, `docs/finops_analysis.md`)로 정량화했다.

- **가정 조건 (100% 합성 단가표)**: 임직원 5,000명(DAU 2,500명 × 20회 × 22영업일 = **월 1,100,000건**), 요청당 평균 1,200 tokens(총 `1,320M tokens/월`), Frontier `$3.00/1M`, sLLM `$0.40/1M`, **sLLM 오프로딩 15%의 분모는 캐시 적중 후 남은 캐시 미스(uncached) 토큰**(*코드 내 `SOFT_BUDGET_DOWNGRADE=true` 80% Soft-Cap 정책 다운그레이드 + 장애 폴백 + 경량 모델 직접 선택으로 구현*).
- **4-VM 클라우드 고정비 `$128.00/월` 항목별 산출 근거**: `Small(1C/2G) × 3` (`$24×3 = $72`) + `Medium(2C/4G) × 1` (`$48`) + `80GB SSD` (`$8`) = **`$128/월`**(상용 NCP/AWS 동급 환산). *(실측 vs 사업모델 구분: Solid Cloud k6 실측 적중률은 **`33.67%`**, 아래 모델의 `35%`는 사업 목표 가정치이며 Redis 256MB/TTL 600s 기준 10분 워킹셋 `~4~10MB`로 메모리 여유 충분.)*

![FinOps 캐시 적중률 × sLLM 오프로딩 월 총비용 민감도 및 손익분기 차트](diagrams/finops-sensitivity.svg)

| 캐시 적중률 | 기준 API 비용 (전량 Frontier) | 최적화 API 비용 (캐시 + sLLM 15%) | 4-VM 인프라 고정비 | 총 월 비용 | 인프라 차감 순절감 | 순절감률 | 임직원 1인당 월 비용 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| **0%** | `$3,960.00` | `$3,445.20` | `$128.00` | `$3,573.20` | `$386.80` | `9.8%` | `$0.715` |
| **20%** | `$3,960.00` | `$2,756.16` | `$128.00` | `$2,884.16` | `$1,075.84` | `27.2%` | `$0.577` |
| **35% (목표)** | **`$3,960.00`** | **`$2,239.38`** | **`$128.00`** | **`$2,367.38`** | **`$1,592.62`** | **`40.2%`** | **`$0.473`** |
| **50%** | `$3,960.00` | `$1,722.60` | `$128.00` | `$1,850.60` | `$2,109.40` | `53.3%` | `$0.370` |

- **손익분기 해석**: sLLM 오프로딩이 전혀 없는(0%) 보수적 조건에서도 캐시 적중률이 **`3.23%`(= `$128 / $3,960`)만 넘으면** 4-VM 게이트웨이 인프라 고정비를 완전히 회수한다. 목표 반복률 35% 달성 시 연간 **`$19,111`** 규모의 순절감과 동시에 PII 0건 유출·예산 초과 0건 거버넌스를 함께 확보한다.

### 7.2 10배 상용 확장 로드맵 (5,000명 → 50,000명 · 월 1,100만 건) 및 리스크 대응
현재 4-VM 구조가 10배 트래픽(`피크 500~1,500 RPS`)으로 확장될 때 가장 먼저 포화되는 병목과 단계별 상용 전환 전략을 선제적으로 도출했다.

| 예상 병목 / 상용화 리스크 | 현재 4-VM 한계 | 10배 확장(5만 명) 상용 해법 | 기대 효과 |
|---|---|---|---|
| **1. PostgreSQL 단일 노드 SPOF & 행 잠금 경합** | `data-core-1` 1대, 부서 행 `SELECT ... FOR UPDATE` 직렬화 | **Patroni + HAProxy Primary-Standby 이중화** + **부서별 Redis 원자 버킷 선차감 후 PG 비동기 배치 정산(하이브리드 원장)** | DB 자동 페일오버 `RTO <= 30s`, 쓰기 처리량 10배 이상 확장 |
| **2. Redis 캐시 메모리·단일 노드 포화** | `maxmemory 256mb`, 단일 인스턴스 | **Redis Sentinel / Cluster (3샤드)** + 부서별 LRU 메모리 쿼터 분리 | 캐시 가용성 99.95%, 대용량 프롬프트 적중률 유지 |
| **3. 정적 2대 Edge 수평 확장 한계** | Keepalived VRRP + VM 2대 고정 | **클라우드 L7 LB(ALB/NLB) + Kubernetes HPA(CPU/RPS/지연 기반 오토스케일)** | 출근/마감 피크 자동 탄력 대응, 무중단 롤링 배포 |
| **4. 비정형 자연어 PII 탐지 한계** | 정규식 7종 패턴 중심(구조화 민감정보 100%) | **경량 한국어 NER/DLP 마이크로서비스 2차 비동기/동기 필터** 결합 | 문맥형 기밀(연봉·인사평가·계약조건) 탐지 커버리지 확대 |
| **5. 자체서명 TLS & 정적 시크릿 운영** | 실습용 자체서명 인증서 + `.env` | **ACME/Let's Encrypt 또는 사내 CA + HSTS**, **Vault/KMS 동적 시크릿**, SIEM(Splunk/ELK) 실시간 감사 로그 연동 | 엔터프라이즈 ISMS-P / ISO 27001 감사 요건 충족 |

---

## 8. 시나리오 대응 — S1(장애) + S4(보안 사고) (배점 20점)

과제 필수 요건(S1 또는 S4 포함 2개 이상)을 상회해 **S1(인프라·업스트림·캐시 3중 복합 장애)**과 **S4(유출 키 악용·PII 대량 유출 시도·비인가 Egress 통제)** 두 핵심 시나리오를 모두 채택하고, W14 표준 **7섹션 + 원인 3분류(트리거·잠재·증폭)** 포스트모템 규격으로 설계·구현했다. (상세 원본: `scenarios/S1_failover_postmortem.md`, `scenarios/S4_security_postmortem.md`)

### 8.1 시나리오 S1 — 순차 3중 복합 장애 드릴 (`edge-app-1` 중단 → `mock-frontier 503` → `Redis` 중단)
- **장애 상황 및 계측 방식 *(범위 정직 고지)***: k6 단계 부하 검증 종료 직후 ① `edge-app-1` Nginx·Keepalived 중단, ② `mock-frontier` `force_503=true` 주입, ③ `data-core-1` Redis 중단을 **순차 드릴**로 수행했다. *(※ k6 피크 부하와 동시 장애를 겹쳐 채팅 성공률 `>= 99%`를 계측한 것이 아니라 각 장애 계층을 분리·순차 실측했음을 투명하게 명시한다.)* W14 표준에 따라 노드 중단 구간은 Prometheus 5xx가 아니라 **`curl 000`(연결 실패)**로 포착해야 하므로, `model-ops-1`에서 실행한 **내부 VIP 1초 프로브**(`scripts/verify_s1_curl_probe.sh` → `https://192.168.10.100/healthz`)로 첫 `000` 시각(감지)과 `200` 복귀 시각(완화)을 초 단위로 계측했다.
- **W03 VIP 소유 vs 백엔드 식별 헤더 해석**: `evidence/s1_curl_probe.log`에서 `t+10s` `edge-app-2`로 VIP가 전환된 뒤 `t+12s~16s` 응답에 `X-ModelPort-Node: edge-app-1`이 다시 찍힌 이유는, 당시 초기 드릴이 `keepalived+nginx`만 중지하고 `edge-app-1:8000` 게이트웨이는 실행 중이어서 VIP를 인계받은 **`edge-app-2` Nginx가 살아있던 `edge-app-1:8000`으로 L7 분산**했기 때문이다. 즉 `X-ModelPort-Node`는 백엔드 식별 헤더이며 VIP 소유 노드(`ip -4 addr`)와 별개임을 실증했고, 이후 `run_solidcloud_all.sh`와 Keepalived `chk_modelport`는 `edge-app-1` 전체(Nginx+Gateway)를 중지·점검하도록 보강 완료했다.
- **원인 3분류 (Trigger · Latent · Amplifying)**:
  - **트리거(Trigger)**: ① `edge-app-1` 중단, ② `mock-frontier` 503 장애, ③ `data-core-1` Redis 컨테이너 중지.
  - **잠재(Latent)**: 단일 Edge 구성 시 우회 경로 부재; `/healthz`에 외부 의존성(Redis/DB)이 묶여 있으면 캐시 장애만으로 정상 앱까지 연쇄 다운될 잠재 위험.
  - **증폭(Amplifying)**: 피크 부하 상태에서 `redis-py` 기본 재시도(요청당 ~7.6초 지연)가 겹치면 워커 풀이 고갈되어 전체 `p95`와 `5xx`가 폭증함 *(로컬 단위 테스트 사례 #3에서 사전 교정)*.

| S1 개선 전후 비교 | 개선 전 *(설계 대조 / 로컬 실측)* | 개선 후 *(Solid Cloud 순차 드릴 실측)* | 검증 근거 |
|---|---:|---:|---|
| 노드 중단 시 감지→완화 (`curl 000` → `200`) | 단일 Edge 시 수동 복구 전까지 중단 *(대조)* | **`2초`** (`t+8s HTTP 000` → `t+10s edge-app-2 200`, 내부 `/healthz` `44/45` = `97.8%`) | `evidence/s1_curl_probe.log` |
| `mock-frontier 503` 구간 채팅 폴백 | 폴백 미구현 시 `502/503` *(대조)* | **`200 OK`** (`fallback=true`, `model=sllm`, 비용 `$0.000237 → $0.0000212`) | `evidence/s1_app_redis_drill.log` |
| Redis 중단 시 응답 상태 및 지연 | 로컬 닫힌 포트 기본 재시도 **`~7.6s`** *(사례 #3)* | **`200 OK` (`Cache: BYPASS`)**, 로컬 Fail-Fast `<= 0.25s`, `ModelPortRedisDegraded` `FIRING` | `s1_app_redis_drill.log` · `prometheus_alerts_snapshot.txt` |
| PostgreSQL 중단 시 무과금 호출 건수 | Fail-Open 시 무제한 과금 위험 *(대조)* | **`0건`** (Fail-Closed `503`) | `test_db_down_fail_closed_503` |

- **S1 실측 타임라인 요약 (`2026-12-08 UTC / 12-09 KST`)**: `15:38:43Z(T+00s)` 내부 VIP 1초 프로브 개시 → `15:38:51Z(T+08s)` `edge-app-1` 중단·첫 `curl 000` 감지 → **`15:38:53Z(T+10s)` `edge-app-2` VIP 승격·`200 OK` 복귀(완화 `2초`)** → `15:39:08Z(T+25s)` `edge-app-1` 재합류 → `15:39:38Z(T+55s)` `frontier 503` 주입·`sllm` 자동 폴백 `200` 확인 → `15:39:39Z(T+56s)` Redis 중지·`BYPASS 200` 및 `FIRING` 확인 → `15:40:38Z~42Z` 백업/복원 `RPO 2s / RTO 2s` 검증.
- **후속 조치(Action Items)**: **P0** Keepalived 이중 헬스체크(`chk_modelport`) + Nginx `proxy_next_upstream` + sLLM 폴백 운영 고정(**담당: 운영자 · 완료**) · **P1** `backup.sh`/`restore.sh` 15분 크론 및 RPO/RTO 검증(**담당: 운영자 · 완료**) · **P2** 차기 실환경 재실측 시 k6 부하 중 동시 장애(채팅 `>= 99%`) 및 단일 Edge 개선 전 대조군 측정, 상용 전환 시 Patroni PG 이중화 도입.

![Grafana 5섹션 27패널 AX 포털 — S1 장애 내성(frontier force_503 주입 스파이크 · Redis errors BYPASS · 4-VM 실시간 CPU) 실측 캡처](../evidence/grafana_ax_portal_infra.png)

### 8.2 시나리오 S4 — 보안 사고 대응 (유출 키 악용 · PII 대량 전송 · 포트 기반 Egress 통제)
- **사고 상황 및 공격 재현 *(계측 경계 정직 고지)***: 마케팅팀 더미 API 키(`mp_demo_mkt_...`) 유출을 가정하고, `tests/load/s4_attack.js`(`45s`, 총 `884` 요청)로 ① 유출 키 대량 호출(5 VU), ② 합성 주민번호·전화·이메일·카드·더미키 프롬프트 유출 시도(2 VU), ③ 무작위 키 추측(2 RPS)을 동시 수행했다. **`T+20s` 시점에 예약 스크립트로 `POST /admin/keys/mkt/rotate`를 호출**해 교체 직후 유출 구 키 전량(`355/355`)이 **`< 1초` 만에 `401 Unauthorized`**로 차단되며 DB·Redis에 PII 원문이 **0건**임을 실증했다. *(※ `T+20s` 로테이션은 Prometheus 경보 수신 후 수동 대응이 아닌 스크립트 예약 실행이며, 경보 `FIRING` 상태는 `T+45s` 스냅샷에서 별도 확인했다. 또한 아웃바운드 검증은 CloudStack 포트 화이트리스트 기준 **HTTPS 443 허용 / 비인가 TCP 25 차단**을 입증한 것이며, 443 목적지 도메인 필터링은 상용 Forward Proxy/Egress Gateway 영역임을 명시한다.)*
- **원인 3분류 (Trigger · Latent · Amplifying)**:
  - **트리거(Trigger)**: 부서 공용 더미 키 유출을 가정한 `s4_attack.js`의 대량 호출 및 PII 포함 프롬프트 반출 시도.
  - **잠재(Latent)**: 초기 데모 키 미교체 상태; Solid Cloud `securitygroupsenabled=false`에서 Docker 기본 포트 게시를 사용할 경우 `ufw`가 우회되어 DB/Redis가 내부망에 과노출될 잠재 위험.
  - **증폭(Amplifying)**: PII 검사가 캐시 뒤에 있거나 Egress 방화벽이 `protocol = all`로 개방되어 있다면 민감 원문이 Redis/로그에 잔존하거나 비인가 포트로 외부 반출되어 피해가 확산됨.

| S4 보안 통제 항목 | 개선 전 *(설계 대조)* | 개선 후 *(Solid Cloud 실측 + 수정 커밋 회귀 검증)* | 검증 근거 |
|---|---|---|---|
| 합성 PII 패턴 차단 & 원문 저장 | `0%` (업스트림 그대로 전달) | **PII `200` 통과 `0건`, Redis 원문 `0건`, DB `audit_logs` 원문 컬럼 부재** *(최초 실측 `422` 206건 중 `card 140건`은 `Math.random()` 소수점 오탐 포함 → Luhn+`(?<![\d.])` 교정 후 회귀 테스트 오탐 `0건`)* | `s4_attack_output.log` · `s4_db_zero_raw_prompt.log` · `test_redteam_hardening.py` |
| 예약 로테이션 후 유출 키 차단 | 수동 환경변수 교체·재기동 | **`/rotate` 호출 `< 1초` 내 구 키 `355/355` 전량 `401` (`s4_revoked_key_accepted=0`)** | `evidence/s4_attack_output.log` |
| 무작위 키 추측 차단 & 경보 발화 | 탐지 불가 | **`100%` `401` 차단**, `ModelPortPIIBlockSpike(page)` · `AuthFailureSpike(ticket)` **`FIRING`** | `prometheus_alerts_snapshot.txt` · Grafana 캡처 |
| 포트 기반 Egress & IaC 정책 차단 | `protocol=all` 허용 시 비인가 포트 반출 | **HTTPS 443 허용 / TCP 25 실차단(`BLOCKED_OK`) + OPA 화이트리스트 `R1~R5` CI 5/5 차단** *(포트 단위 정책; 443 목적지 필터는 상용 영역)* | `s4_db_zero_raw_prompt.log` · CI 5잡 |
| 감사 원장 위변조 방지 | 일반 계정(`DELETE` 가능) | **`modelport_app` append-only (`INSERT/SELECT`만 허용 — CI `DELETE` 거부 실증)** | `app/gateway/sql/02-app-role.sh` · PG16 CI |

- **S4 실측 타임라인 요약 (`2026-12-08 UTC / 12-09 KST`)**: `15:39:44Z(T+00s)` `s4_attack.js` 884요청 공격 개시 → `15:39:45Z(T+01s)` PII 5종 패턴 `422` 선행 차단(원문 미에코 100%) → **`15:40:04Z(T+20s)` 예약 `/admin/keys/mkt/rotate` 실행(`200`)** → **`15:40:05Z(T+21s)` `< 1초` 만에 구 키 `355/355` 전량 `401` 차단** → `15:40:29Z(T+45s)` Prometheus `ModelPortPIIBlockSpike`/`AuthFailureSpike` `FIRING` 확인 → `15:40:35Z` DB `audit_logs` 원문 컬럼 부재 확인, Redis PII 원문 `0건`, Egress TCP 25 차단 확인.
- **후속 조치(Action Items)**: **P0** 배포 직후 데모 키 일괄 로테이션 런북 적용(**담당: 운영자 · 완료**) · **P0** GitHub Actions `Gitleaks + Blocking Trivy Config/Image + OPA 화이트리스트 + Promtool` 5잡 필수 게이트 유지(**담당: 운영자 · 완료**) · **P0(레드팀 사후 교정)** 최초 S4 실측 로그에서 `card 140건`으로 과집계된 원인이 `s4_attack.js`의 `Math.random()` 16자리 소수점이 구버전 `\d{16}` 패턴에 오탐 매칭된 것임을 규명하고, `pii.py`에 **Luhn 체크섬 + 소수점/연속숫자 배제(`(?<![\d.])`)**를 적용하고 `s4_attack.js`를 영숫자 토큰(`.toString(36)`) 및 `ROTATE_AT` 즉시 기준으로 교정·회귀 검증 완료(`test_redteam_hardening.py`).

![Grafana 5섹션 27패널 AX 포털 — FinOps 부서별 예산·캐시 적중·토큰 절감 및 S4 보안 가드레일(PII 5종 차단 · 401 인증 실패 급증) 실측 캡처](../evidence/grafana_ax_portal_security.png)

> *(캡처 시점 각주: 우측 상단 `예산 차단 429` 패널의 `No data`는 S4 보안 공격 구간에서 예산 한도 초과(`429`) 트래픽을 발생시키지 않아 시계열이 비어 있던 상태이며, 동시성 예산 `429` 차단 불변식은 `tests/integration/test_postgres_concurrency.py`(실 PG16 CI) 및 AX 콘솔 30셀 매트릭스에서 별도 검증 완료되었다.)*

---

## 부록 — W01~W14 수업 핵심 매핑, 제출물 구성 및 재현 명령어

### A.0 W01 ~ W14 전체 주차 수업 핵심 개념 ↔ ModelPort Lite 반영 매핑표
| 주차 | 강의 핵심 주제 | ModelPort Lite 반영 내용 | 근거 파일 및 증빙 |
|---|---|---|---|
| **W01** | 다중 서버 분할 트레이드오프, OSI/TCP-IP 지연 분해, Solid Cloud VPN·네트워크·Egress | 4-VM Blast Radius vs 운영 복잡도, DNS(`UDP 53`)≠`TCP 80/443`, PF≠방화벽, `rt`/`urt` 지연 분해 | `REPORT.md` §1.4·§2.1·§2.2, `terraform/network.tf` |
| **W02** | 워크로드 기반 VM 사이징, 4단계 웹 장애 진단 | `Small×3 + Medium×1` 할당 vs 워크로드(`--workers 1`, `shared_buffers=128MB`), 4단계 진단 체크리스트 | `REPORT.md` §2.1·§3.3, `terraform/main.tf` |
| **W03** | SPOF 제거, Keepalived VRRP VIP Failover, VIP 소유 vs 백엔드 구분 | `edge-app-1/2` VIP `.100` `2초` 자동 전환, `chk_modelport` 이중 헬스체크, `X-ModelPort-Node` 구분 해석 | `config/keepalived/`, `evidence/s1_curl_probe.log` |
| **W04** | Nginx L7 리버스 프록시, 패시브 헬스체크, Stateless 앱 vs 공유 DB SPOF | L7 경로 분기표(`/metrics 404`, `/admin/ 5r/s`), `max_fails=2`, Edge 무상태화 & `data-core-1` SPOF 명시 | `config/nginx/nginx.conf`, `REPORT.md` §2.4 |
| **W05** | 웹 캐시 vs 데이터 캐시, 캐시 적중률 및 HIT 시 생략 단계 | Nginx 웹캐시 의도적 배제(Step 1·2 우회 방지), 부서 격리 Redis HIT 시 Step 4·5 생략(`$0`, `33.67%` 실측) | `app/gateway/cache.py`, `evidence/k6_improved.json` |
| **W06** | Prometheus Pull·`up`·`rate()`·`histogram_quantile()`, `PENDING`/`FIRING`, Alertmanager 구분 | 15초 Pull, `up{job="modelport-gateway"}` 분리, `for:` `PENDING→FIRING` 단위 테스트, Alertmanager 미배치 정직 고지 | `config/prometheus/`, `tests/prometheus/alerts_test.yml` |
| **W07** | 전송 암호화 경계, SSH 키 권한, DB 최소 권한 | Client→Nginx TLS vs 내부 평문 구간 도식·고지, `~/.ssh` `700`/`600`, `modelport_app`(append-only)·`modelport_monitor` | `diagrams/architecture-4vm.svg`, `sql/02-app-role.sh` |
| **W08** | IaaS 책임 공유 모델, Shift Left, OpenSSH first-match-wins, AI 6가드레일, FinOps | `00-modelport-hardening.conf`, 5잡 Shift-Left CI, Trivy/OPA 전후표, FinOps 2D 민감도 SVG 차트 | `cloud-init.tftpl`, `diagrams/finops-sensitivity.svg` |
| **W09** | Terraform 선언적 IaC, 모듈, `count`, `expunge=true`, State/잠금 트레이드오프, Cold RTO | CloudStack `~> 0.5.0` 10/10 실생성, `destroy→apply→/readyz` `506s`, 로컬 vs 원격 State·멱등성 분석 | `terraform/`, `evidence/terraform_repro_rto.log` |
| **W10** | VM vs 컨테이너 커널 차이, 멀티스테이지 빌드, 레이어 캐시, 비루트 UID, Trivy 이미지 | `builder→runtime` 멀티스테이지 Dockerfile, `USER 10001`, `read_only`, `cap_drop: ALL`, `trivy image --ignore-unfixed` | `app/*/Dockerfile`, `.github/workflows/ci.yml` |
| **W11·W12** | K8s 프로브(`liveness`/`readiness`), `ConfigMap`/`Secret`(base64≠암호화), 자원 상한, CI 커밋 추적, HPA | `/healthz` vs `/readyz`, 4개 Compose `deploy.resources.limits`, OCI `GIT_SHA` 라벨, K8s 9항목 대응표(미배포 명시) | `docker-compose*.yml`, `REPORT.md` §2.4 |
| **W13** | SLI/SLO/SLA 구분, Fast+Slow 다중 창 번레이트, `page` vs `ticket`, k6 단계 부하 & 꼬리 지연 | SLO 99.5% · Fast `14.4× page` + Slow `6× ticket`, k6 `10→30→60 VU` `+12.5% RPS / -32.2% avg` · Closed-Model 분석 | `config/prometheus/alerts.yml`, `tests/load/k6_load.js` |
| **W14** | RPO/RTO 정량 검증, 백업 무결성(`exit 2`), AIOps 읽기/승인 분리, 7섹션 포스트모템 | `backup/restore.sh` 카나리 `RPO 2s / RTO 2s`·변조 `exit 2`, `.claude/settings.json` + `PydanticAI` HITL, S1·S4 포스트모템 | `scripts/backup.sh`·`restore.sh`, `agent.py`, `scenarios/` |

### A.1 Public GitHub 저장소 및 제출물 구조
- **Public GitHub URL**: `https://github.com/Suya020504/modelport-lite` (`main` 브랜치, Gitleaks 0 leaks)
- **제출 아카이브 핵심 구조** (`scripts/package_submission.ps1`로 민감 파일 0건 감사 후 자동 패키징):
  - `REPORT.md`, `REPORT.pdf` (1:1 동일 내용), `README.md`, `SPEC.md`, `CLAUDE.md`, `AGENTS.md`, `ai-log.md`, `THIRD_PARTY.md`, `docs/ADR.md`, `docs/INTERVIEW_FAQ.md`
  - `.claude/settings.json`, `.github/workflows/ci.yml`, `terraform/` (`tfvars`/`tfstate` 제외), `policy/`, `app/`, `config/`, `docker-compose*.yml`, `scripts/`, `tests/`, `docs/`, `scenarios/`, `evidence/`

### A.2 제3자(조교/평가자) 재현 실행 순서
```bash
# 1. 로컬 단위·동시성·보안·PydanticAI HITL·GPT-6·SSE 테스트 (73/73 PASS, 실 PG16 modelport_app CI 2/2 PASS = 75건)
pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python -m pytest -v

# 2. FinOps 민감도 분석 및 SVG 차트 재실행
python scripts/analyze_finops.py --baseline evidence/k6_baseline.json --improved evidence/k6_improved.json --out docs/finops_analysis.md --svg docs/diagrams/finops-sensitivity.svg

# 3. Solid Cloud Terraform 배포 (DKU OpenVPN 연결 및 terraform.tfvars 준비 후)
cd terraform
terraform init
terraform fmt -check -recursive && terraform validate
terraform plan -out=tf.plan
terraform show -json tf.plan > tfplan.json
conftest test tfplan.json -p ../policy/
terraform apply tf.plan

# 4. 4-VM 서비스 배포 및 k6·S1·S4·백업/복원 일괄 실측
cd ..
./scripts/run_solidcloud_all.sh ~/.ssh/modelport_ed25519

# 5. 보고서 PDF 재생성 및 제출 ZIP 패키징
python scripts/build_report_pdf.py
powershell -ExecutionPolicy Bypass -File scripts/package_submission.ps1
```

### A.3 참고 자료 및 오픈소스 출처
- 단국대학교 2026-2 「인프라 설계 및 구축」 과제 안내서 및 W01~W14 공식 실습 교안
- Solid Cloud CloudStack Provider 참조 패턴: `https://github.com/dku-infra-course/lab1`
- 전체 사용 패키지·컨테이너 이미지·도구 버전 및 라이선스 상세 목록: `THIRD_PARTY.md`
