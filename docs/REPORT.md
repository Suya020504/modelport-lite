# ModelPort Lite — 기업 AI 예산 효율화(FinOps) · PII 보안 가드레일 · 무중단 AX 운영 플랫폼 최종 보고서

> **과목**: 단국대학교 2026학년도 2학기 「인프라 설계 및 구축」 최종 개인 과제  
> **대상 클라우드**: Solid Cloud 2.0 (Apache CloudStack, Zone `DKU`, 학생 쿼터 `6 vCPU / 12 GiB`)  
> **Public GitHub 저장소**: `https://github.com/Suya020504/modelport-lite`  
> **데이터·보안 원칙**: 본 보고서와 코드의 모든 부서·API 키·프롬프트·토큰 단가는 **100% 합성/모의 값**이며, 실제 개인정보·유료 LLM 과금·실제 인증키는 코드·문서·Git 이력·제출 ZIP 어디에도 포함하지 않았습니다.

---

## 요약 및 채점 항목 매핑 (Executive Summary)

| 항목 | 내용 |
|---|---|
| **프로젝트 한 줄 정의** | 전사 생성형 AI 도입 시 발생하는 **예산 폭주(FinOps)·개인정보(PII) 유출·서버/모델 장애**를 5단계 검문소 AI Gateway와 Grafana 5섹션 27지표 패널(총 32블록) AX 운영 포털로 통제하고, Solid Cloud 4-VM 3계층 IaC 환경에서 정량 실증하는 플랫폼 |
| **인프라 규모** | 4-VM 3계층 (`Small × 3 + Medium × 1 = 5 vCPU / 10 GiB`), 격리 네트워크 `192.168.10.0/24`, Virtual Router Source NAT `10.0.1.95`, Keepalived VIP `192.168.10.100` |
| **핵심 우선순위** | **1순위: 보안·규제** (PII 선행 `422` 차단·원문 미저장, 망분리, OPA/Trivy/Gitleaks) · **2순위: 비용 효율(FinOps)** (동시성 안전 예산 예약, Redis 정확 캐시 `$0`, sLLM 폴백) · **보조: 가용성(SLO 99.5%)** |
| **FinOps 경제성 (모의)** | 5,000명·월 110만 건·캐시 적중률 35% 가정 시 기준 월 API 비용 `$3,960.00` → 4-VM 인프라 고정비(`$128`) 포함 월 `$2,367.38` (**월 `$1,592.62` / 40.2% 순절감**, 임직원 1인당 월 `$0.473`) |
| **자동 검증 통과 현황** | GitHub Actions DevSecOps CI 4개 잡 전량 녹색 — **Gitleaks 0 leaks**, **Terraform fmt/validate/tflint v0.54.0/Blocking Trivy(`exit-code: 1`, `terraform`·`app`·`docker-compose.yml`) PASS**, **OPA 화이트리스트 정상 6/6 + 위반 5/5 차단**, **Promtool 18규칙 PASS**, **pytest 70/70(로컬·PydanticAI HITL·멀티벤더 포함) + 실 PostgreSQL 16(`modelport_app` 최소권한) CI 동시성·RBAC 2/2 PASS** |
| **Solid Cloud 실측 요약** | **전 항목 실환경 측정 완료 및 `terraform destroy` 정리 완료**: k6 **`28.94 → 32.55 RPS (+12.5%)` · 평균 지연 `-32.2%` · 캐시 적중 `33.67%` · 모의 단가 `-28.6%`**, S1 내부 Keepalived VIP 전환 **`2초`**, S4 키 교체 **`< 1초`**(`355/355` 구 키 `401` · PII 원문 `0건`), W14 백업/복원 **설계 크론 `RPO ≤ 15분` / 카나리 실측 `RPO 2초 · RTO 2초`**(변조 `exit 2`), `destroy → apply → /readyz 200` **IaC Cold RTO `506초(8분 26초)`** |

| 평가 영역 | 배점 | 본 보고서 장 | 핵심 근거 및 증빙 |
|---|---:|---|---|
| ① 기획·요구사항 | 8 | 1장 | 규모 가정(5,000명/월 110만 건), 우선순위 1·2위, 4대 트레이드오프, 비범위 선언, FR-01~08 |
| ② 인프라 설계 | 20 | 2장 | 4-VM 3계층 아키텍처 SVG, 5단계 파이프라인 SVG, `ufw` + `network_mode: host`, Keepalived 이중 헬스체크/Nginx HA, Grafana 5섹션 27패널(32블록), `docs/ADR.md` |
| ③ 구축·재현성 | 12 | 3장 | CloudStack `~> 0.5.0` 모듈화 IaC, 10/10 실생성, v5 AX 콘솔 로컬 Chrome 검증 캡처 2종, **`destroy→apply→/readyz` Cold RTO `506초` 실증** |
| ④ 검증·수치 | 15 | 4장 | `pytest 70 + 실 PG16(modelport_app) CI 2 = 72건 PASS`, PydanticAI HITL 승인 테스트, **k6 `+12.5% RPS / -32.2% avg / 33.67% HIT`**, Grafana 실캡처, **W14 설계 RPO ≤ 15m / 카나리 `RPO 2s / RTO 2s`** |
| ⑤ 보안·DevSecOps | 10 | 5장 | 5계층 심층방어, Blocking Trivy(`exit-code:1`), OPA 화이트리스트 `R1~R5` 5/5 차단, Promtool CI, `sshd`/`ufw` 4-VM 실측, `THIRD_PARTY.md` |
| ⑥ AI 활용 | 8 | 6장 | 1파일 1AI 분업, `.claude/settings.json` W14 하네스, **실제 AI 오류 포착·교정 및 3-AI 레드팀 보완 10건** (`ai-log.md`) |
| ⑦ 창의·상용화 | 7 | 7장 | FinOps 민감도(0/20/35/50%)·손익분기 모델, 5만 명(10배) 상용 확장 로드맵 및 리스크 완화 |
| ⑧ 시나리오 대응 | 20 | 8장 | 필수 시나리오 2종(**S1 3중 장애 VIP `2초`** + **S4 유출 키 `< 1초` `401` · PII 0건 · Egress 차단**) 7섹션 포스트모템 & Grafana 캡처 |
| 가산점: GitHub 공개 | +2 | 부록 | Public 저장소(`Suya020504/modelport-lite`), `Gitleaks` 0 leaks, 마스킹된 증빙·문서화 |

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
| 평균 처리량 / 피크 집중(10~15배) | 평시 `1.74~10 RPS` / **피크 `50~150 RPS`** | 출근(09~10시)·보고 마감 집중 반영; `k6` `10 → 30 → 60 VU` 단계 부하로 포화점 계측 |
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
| **FR-05** | 모의 AI 호출·자동 폴백 | OpenAI `messages[]`/`prompt` 양쪽 지원, `mock-frontier`(1.5s) 503/타임아웃 시 `mock-sllm` 1회 자동 폴백(`fallback=true`, 캐시 미저장), 양쪽 실패 시 예약금 해제 후 `502`, 예산 초과 정산분은 `modelport_budget_overrun_usd_total` 계측 | `app/gateway/upstream.py`, `app/mock_llm/main.py`, `test_6*_fallback*` |
| **FR-06** | 관리자 운영·키 교체 | `X-Admin-Key` 보호: `/admin/summary`, `/admin/keys/{dept}/rotate`(즉시 폐기 + 선택적 무중단 `grace_seconds`), `/admin/reap-reservations`(만료 예약금 회수), `/admin/upstream-fault`(S1 장애 주입) | `app/gateway/main.py`, `test_8_key_rotation_old_401_new_200`, `test_redteam_hardening.py` |
| **FR-07** | 운영 콘솔 & AX 포털 | 해시 기반 엄격 CSP 단일 HTML v5 콘솔(`GET /`, 보안 X-Ray·30셀 동시성 매트릭스·ROI 스케일러·15초 투어) + Grafana 5섹션 27지표 패널(총 32블록) AX 운영 포털 | `console.html`, `test_console_served_with_strict_csp` |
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

### 2.2 네트워크 격리, `ufw` 동-서 방화벽 및 `network_mode: host` 설계 근거
Solid Cloud 2.0은 **`securitygroupsenabled = false`** 환경이므로, 격리 네트워크(`DefaultIsolatedNetworkOfferingWithSourceNatService`, `192.168.10.0/24`) 내부 VM 간 트래픽을 통제할 유일한 동-서(East-West) 방화벽은 각 VM의 호스트 **`ufw`**이다.

- **Docker의 `ufw` 우회 방지**: Docker 기본 브리지 포트 게시(`ports: "5432:5432"`)는 `iptables`의 `DOCKER-USER`/`PREROUTING` 체인을 직접 삽입해 호스트 `ufw` 규칙을 우회한다. 이를 원천 차단하기 위해 4-VM용 Compose(`docker-compose.edge.yml`, `data.yml`, `ops.yml`) 전 서비스에 **`network_mode: host`**를 적용하고, PostgreSQL·Redis는 `127.0.0.1`과 `192.168.10.20`에만 바인딩했다.
- **경계(North-South) 최소 개방**: Virtual Router Ingress 방화벽은 DKU OpenVPN 클라이언트 대역(`10.8.0.0/24`)과 OpenVPN 게이트웨이 SNAT 대역(`10.0.0.0/24`, 실측 `SSH_CLIENT=10.0.0.10`)만 허용하며 `0.0.0.0/0` 개방을 금지한다. Egress 방화벽은 내부 출발지 `192.168.10.0/24`에 대해 **TCP `80`, `443`, UDP `53`, ICMP**만 화이트리스트로 허용해 비인가 데이터 반출(S4)을 네트워크 계층에서 차단한다.

| 대상 VM | `ufw` 인바운드 허용 규칙 (기본 정책: `deny incoming`) | 차단/격리 의도 |
|---|---|---|
| `edge-app-1/2` | `22/tcp`(VR `192.168.10.1`), `80/443/tcp`(전체), `8000/tcp`(`.10`, `.11`, `.30`만), `9100/tcp`(`.30`만), VRRP `proto 112`(피어 Edge) | 외부에서 앱 `:8000`·`/metrics` 직접 접근 차단(Nginx `:443`에서 `/metrics`는 `404` 반환) |
| `data-core-1` | `22/tcp`(VR), `5432/tcp` & `6379/tcp`(`.10`, `.11`, `.30`만), `9100/9187/9121/tcp`(`.30`만) | Edge/Ops 외 모든 경로의 DB·Redis·Exporter 접근 원천 차단 |
| `model-ops-1` | `22/tcp`(VR), `3000/tcp`(VR), `8001/8002/tcp`(`.10`, `.11`만), `9090/tcp`(`192.168.10.0/24`) | Mock LLM과 Prometheus는 내부망 전용, Grafana만 VPN 경유 관리 접속 |

### 2.3 고정 5단계 검문소 요청 파이프라인 (`POST /v1/chat/completions`)
모든 AI 요청은 순서가 고정된 5단계 검문소를 통과하며, 각 단계의 장애 모드(Fail-Closed vs Graceful Degradation)를 보안과 가용성 우선순위에 따라 다르게 설계했다.

![ModelPort Lite 5단계 검문소 파이프라인](diagrams/pipeline-5step.svg)

1. **1단계 — 부서 API 키 인증 (`401`)**: 요청 헤더 `X-API-Key`의 SHA-256 해시를 PostgreSQL `api_keys`(`is_active = true`)와 대조한다. FastAPI 본문 JSON 검증보다 먼저 인증을 수행해 무효 키의 리소스 남용을 차단한다.
2. **2단계 — PII 정규식 가드레일 (`422`, 캐시 선행)**: 캐시 조회보다 **반드시 선행**한다. NFKC 정규화 및 Zero-width 문자 제거 후 7종 패턴(주민번호·휴대전화·이메일·16자리 카드번호·`sk-`/`AKIA`/`mp_` 키)을 탐지한다. 적발 시 원문 프롬프트를 **DB·Redis·로그 어디에도 저장하지 않고** `{dept_id, pii_type, timestamp}`만 감사 테이블에 기록한 뒤 `422`를 반환한다.
3. **3단계 — 부서 격리 Redis 정확 캐시 (`HIT $0` / 장애 시 `BYPASS`)**: 캐시 키 `mp:v1:{dept_id}:{model}:{policy_ver}:{sha256(norm_prompt)}`로 부서·모델·정책버전을 완벽히 격리한다. 적중 시 모의 비용 `$0`과 헤더 `X-ModelPort-Cache: HIT`로 즉시 응답한다. Redis 장애 시에는 5초 서킷브레이커가 열려 요청당 0.25초 이내로 캐시를 우회(`BYPASS`)하고 정상 `200` 응답을 유지한다.
4. **4단계 — PostgreSQL 동시성 안전 예산 예약 (`429` / DB 장애 시 Fail-Closed `503`)**: 모델 호출 전 최대 예상 비용(`(prompt_tokens + 256) × unit_price`)을 `SELECT ... FOR UPDATE` 행 잠금 트랜잭션으로 선점한다. `spent_usd + reserved_usd + this_reserve > monthly_budget_usd`이면 즉시 `429`로 차단하며, DB 스키마 수준의 `CHECK (spent_usd + reserved_usd <= monthly_budget_usd)` 제약으로 이중 방어한다. DB 장애 시에는 무제한 미청구 호출을 막기 위해 **Fail-Closed(`503`)**로 동작한다.
5. **5단계 — 업스트림 호출 · 자동 폴백 · 정산 (`200` / `502`)**: 기본 `mock-frontier`(타임아웃 `1.5s`) 호출이 `503` 또는 타임아웃으로 실패하면 저비용 `mock-sllm`으로 **1회 자동 폴백**(`X-ModelPort-Fallback: true`, 폴백 응답은 캐시 오염 방지를 위해 Redis에 저장하지 않음)한다. 응답 완료 시 실제 토큰 비용으로 정산(`reserved_usd` 해제, `spent_usd` 가산)하고 append-only `audit_logs`에 기록한다. 양쪽 모델이 모두 실패하면 예약금을 즉시 해제하고 `502`를 반환한다.

### 2.4 고가용성(HA) · 헬스체크 분리 · 관측성 격리
- **Keepalived VRRP + Nginx L7 LB (및 Solid Cloud 외부 포트 제약 명시)**: `edge-app-1`(`MASTER`, 우선순위 110)과 `edge-app-2`(`BACKUP`, 100)가 내부 VIP `192.168.10.100`을 공유한다. 레드팀 보완을 통해 `chk_modelport` 스크립트가 **로컬 Nginx(`127.0.0.1/healthz`)와 로컬 FastAPI Gateway(`127.0.0.1:8000/healthz`) 양쪽 모두**를 점검하도록 강화했고, Nginx는 `upstream modelport_gateways`에 `max_fails=2 fail_timeout=5s`와 `proxy_next_upstream error timeout http_502 http_503`을 적용한다. *(정직한 인프라 제약: Solid Cloud 2.0 단일 Source NAT IP는 외부 `443`을 `edge-app-1`에만 정적 포워딩할 수 있으므로 외부 VPN 경로는 `443`/`8443`으로 분리했고, Keepalived VIP `2초` 자동 전환은 내부망 VIP(`.100`) 기준 실측이다 — 상용 전환 시 매니지드 ALB/NLB로 대체, `docs/ADR.md` ADR-004 참조.)*
- **`/healthz`와 `/readyz` 분리**: `/healthz`는 의도적으로 PostgreSQL·Redis를 검사하지 않는다. Redis 장애가 Keepalived VIP 강등이나 정상 게이트웨이 컨테이너의 연쇄 재시작으로 번지는 캐스케이드 장애를 원천 방지하기 위함이다. 의존성 상태는 `/readyz`(콘솔 상단 3분할 헬스 스트립 연동)와 Prometheus 메트릭으로 별도 관측한다.
- **관측성 격리 및 Grafana AX 운영 포털**: Prometheus(`:9090`)와 Grafana(`:3000`)를 별도 VM(`model-ops-1`)에 배치해 Edge 노드 장애(S1) 중에도 실시간 메트릭 수집과 경보 발화가 끊기지 않는다. Prometheus에는 W13 표준 **18개 레코딩·알림 규칙**(`config/prometheus/alerts.yml`, 분모 0 방지 `or vector(0)` 보강 및 CI `promtool` 자동 검증)을 적용했고, Grafana는 프로비저닝 JSON(`modelport-ax-portal.json`)으로 **5개 섹션 Row + 27개 지표 패널(총 32블록)**을 자동 배포한다.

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

- **Solid Cloud 수업 규격 100% 준수**:
  - `expunge = true`를 모든 VM에 강제해 `terraform destroy` 시 휴지통(Destroyed) 상태의 쿼터 누수를 원천 차단했다(OPA `R3a`로 자동 검증).
  - `/etc/ssh/sshd_config.d/99-modelport-hardening.conf`로 클라우드 이미지 기본 `50-cloud-init.conf`의 비밀번호 로그인 설정을 덮어쓰고, SSH 공개키(`ed25519`) 기반 인증을 적용했다.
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

### 3.3 서비스 배포 자동화 및 AX 운영 콘솔 UI 실증
Terraform 완료 후 DKU OpenVPN(`10.8.0.0/24`)이 연결된 상태에서 단일 명령 `./scripts/run_solidcloud_all.sh ~/.ssh/modelport_ed25519`을 실행하면 ① 4-VM `cloud-init`/`sshd -T`/`ufw` 감사, ② 일회성 합성 비밀번호 자동 생성 및 `deploy_to_vms.sh` 배포(자체서명 SAN TLS 인증서·host Compose·Keepalived 기동), ③ 스모크 점검, ④ k6 Baseline vs Improved + FinOps 분석, ⑤ S1 복합 장애, ⑥ S4 보안 사고, ⑦ W14 백업·복원 RPO/RTO 검증까지 일괄 수행된다.

아래는 레드팀 UX/보안 개편을 완료한 `app/gateway/static/console.html`(v5)을 **로컬 FastAPI + Chrome Playwright 실구동 환경**에서 검증한 화면 캡처이다. 해시 기반 엄격 CSP(`default-src 'none'`, 외부 CDN·인라인 `style` 속성 **0건**, CSP 오류 **0건**) 아래에서 `/readyz` 3분할 헬스 스트립, 5단계 파이프라인 기술 스펙 인스펙터, 실시간 **보안 X-Ray(전각 우회 감지)**, **Before/After 비교 카드**, **30셀 동시성 레이스 매트릭스(`18 승인 / 12 HTTP 429 차단`)**, **기업 규모(`1× / 10만 / 100만 콜`) ROI 환산기**가 정상 동작함을 확인했다. *(※ Solid Cloud 4-VM은 실측 완료 후 비용·쿼터 정리 원칙에 따라 `terraform destroy` 완료되었으므로 본 v5 UI 캡처는 로컬 실구동 검증 증빙임을 명시한다.)*

![ModelPort Lite v5 AX 운영 콘솔 로컬 실구동 화면 (Studio Light — 5단계 Cache HIT $0 · 실시간 보안 X-Ray 전각 감지 · Before/After 비교 · 월 100만 콜 FinOps ROI 환산)](../evidence/console_paper_report.png)

![ModelPort Lite v5 AX 운영 콘솔 로컬 실구동 화면 (True Obsidian Dark — 동일 검증 세션)](../evidence/console_graphite_live.png)

### 3.4 `terraform destroy → terraform apply` 완전 재현성 실측 (W09 기준)
실제 Solid Cloud 2.0 환경에서 기존 10개 리소스를 전량 삭제한 뒤 `terraform apply` → 4-VM `cloud-init status --wait` → `scripts/deploy_to_vms.sh` → `/readyz 200` 복구 → 최종 `terraform destroy` 정리까지 전 과정을 무개입으로 실측했다(`evidence/terraform_repro_rto.log`, `2026-12-08T15:48:54Z ~ 15:58:34Z`).

| 단계 | 실행 명령 | 실측 시간 | 검증 확인 항목 |
|---|---|---:|---|
| 1. 전체 삭제 (`expunge`) | `terraform destroy -auto-approve` | **`38s`** | 10/10 리소스 제거(`VM 4대 16s + 네트워크 6s`), `expunge=true`로 Solid Cloud 쿼터 `0 vCPU / 0 GiB` 즉시 회수 |
| 2. 전체 재생성 | `terraform apply -auto-approve` | **`85s`** *(1분 25초)* | 신규 네트워크(`94db4fbb-...`), 동일 고정 사설 IP(`.10/.11/.20/.30`) 및 10/10 리소스 오류 없이 1회 재생성 |
| 3. 부팅·초기화 완료 | 4-VM `cloud-init status --wait` | **`262s`** *(4분 22초)* | **4/4 VM 모두 `status: done` + `Docker 29.1.3`** · `sshd` 키 전용(`PasswordAuthentication no`) · `ufw active` 완료 |
| 4. 서비스 배포·준비 | `scripts/deploy_to_vms.sh` → `/readyz 200` | **`159s`** *(2분 39초)* | `edge-app-1`/`edge-app-2` `/readyz 200` (`postgres: ok, redis: ok`), Keepalived VIP `.100`, Grafana `11.2.0 ok` |
| **합계 (IaC Cold RTO)** | `apply` 개시 ~ 전 계층 `/readyz 200` 복구 | **`506s` (8분 26초)** | 증빙 로그: `evidence/terraform_repro_rto.log` |
| 5. 최종 자원 정리 | 실측 종료 후 `terraform destroy -auto-approve` | **`36s`** | 10/10 삭제·`expunge` 완료 (`#공지사항 11/25` 미사용 VM 정리 원칙 준수, 잔여 자원 0개) |

---

## 4. 검증 · 수치 (배점 15점)

### 4.1 단위 · 동시성 · 보안 · PydanticAI HITL 자동 테스트 (`pytest 70 + 실 PG16(modelport_app) CI 2 = 72건 PASS`)
로컬 환경(Windows Python 3.13) 및 GitHub Actions CI(Ubuntu Python 3.12 + `postgres:16-alpine` 서비스 컨테이너 + `02-app-role.sh` 최소권한 `modelport_app` 부트스트랩) 양쪽에서 **70개 단위·하드닝·에이전트 테스트와 2개 실 PostgreSQL 16 동시성·RBAC 통합 테스트(총 72건)** 전량 통과를 검증했다.

| 테스트 스위트 | 건수 | 핵심 검증 내용 | 실행 결과 |
|---|---:|---|---|
| `tests/unit/test_pii.py` | 18 | 합성 주민번호·전화·이메일·카드·`sk-`/`AKIA`/`mp_` 키 + 전각·Zero-width 우회 12종 `422` 탐지 및 정상 문장 6종 오탐 0건 | **18 / 18 PASS** |
| `tests/unit/test_pipeline.py` | 24 | 정상 `200`, 캐시 `HIT $0`, 타 부서 `MISS` 격리, PII 7종 원문 DB/Redis 미저장, **20스레드 동시성 Barrier 예산 불변식**, `frontier 503`/타임아웃 1회 폴백, 양쪽 장애 `502` 예약 해제, Redis 다운 우회, 키 교체 `401→200`, DB 다운 Fail-Closed `503`, 엄격 CSP 콘솔 | **24 / 24 PASS** |
| `tests/unit/test_redteam_hardening.py` | 13 | **Luhn(15/16자리) + 소수점 배제**, 혼합 구분자·유니코드 하이픈(`U+2010`)·`+82` 국제번호 차단, 출력 PII 마스킹 + `X-ModelPort-Output-Redacted: true`, OpenAI `messages[]`, **원자적 `Idempotency-Key` (`409` 경합 / `422` 페이로드 불일치)**, **월 예산 UTC 자동 롤오버**, **TTL 회수 후 지연 정산 이중차감 방지**, **80% Soft-Cap `sllm` 다운그레이드**, **`grace_seconds` 무중단 키 교체**, ReDoS 선검사 | **13 / 13 PASS** |
| `tests/unit/test_mock_llm.py` | 4 | 결정적 응답(프롬프트 미에코), 런타임 `force_503` 토글, fault 토큰 보호, `FAIL_RATE=1` | **4 / 4 PASS** |
| `tests/unit/test_cache.py` | 3 | 부서·모델·정책 키 격리, **실제 닫힌 포트 Redis Fail-Fast(`<= 0.25s`)**, 서킷브레이커 복구 | **3 / 3 PASS** |
| `tests/unit/test_store.py` | 3 | PostgreSQL 불능 시 Fail-Closed, 정산/해제 불변식 유지, **`audit_logs` 스키마에 프롬프트 원문 컬럼 부재** | **3 / 3 PASS** |
| `tests/unit/test_agent_and_usage.py` | 5 | **오픈소스 `PydanticAI` HITL SRE 에이전트**(`@agent.tool` 읽기 3종 · `requires_approval=True` 정지→승인 실행 / 거부 취소 · `UsageLimits`), **`GET /v1/usage/me` 팀 셀프 사용량 & OpenAI SDK `Bearer` 호환**, **OpenAI → Anthropic Claude 크로스벤더 자동 폴백 + `genai-prices` 단가 정산** | **5 / 5 PASS** |
| `tests/integration/test_postgres_concurrency.py` | 2 | **GitHub Actions 실 `postgres:16-alpine` + `modelport_app` 최소권한 환경**: 20스레드 `FOR UPDATE` Barrier + `DELETE audit_logs` 거부(append-only 실증) + 월 롤오버 + 회수 후 지연 정산 안전성 + 원자적 멱등성 + 유예 키 교체 | **2 / 2 PASS (CI PG16)** |
| **정적·설정 사전 검증** | 5종 | **Blocking Trivy(`exit-code: 1`, `terraform/`·`app/`·`docker-compose.yml`)**, **CI `promtool check/test rules`(18 rules PASS)**, `nginx -t`(**OK**), `pglast`(**SQL OK**), `OPA Conftest`(화이트리스트 **6/6 + 5/5**) | **전 항목 PASS** |

### 4.2 SLI / SLO 정의 및 알림 체계 (W13 표준)
`config/prometheus/alerts.yml`에 W13 강의 표준에 따라 사용자 체감 장애는 `page`, 성능·비용·캐시 저하는 `ticket`으로 분리 설계했다. (`422` PII 차단과 `429` 예산 차단은 정상 정책 집행이므로 가용성 오류에서 제외하고, `5xx`인 `502`/`503`만 오류로 산정한다.)

| SLI / SLO 지표 | 목표치 | PromQL 정의 (`config/prometheus/alerts.yml`) | 알림 등급 및 발화 조건 |
|---|---|---|---|
| **가용성 SLO** | **99.5%** *(30일 에러버짓 216분)* | `sum(rate(http_requests_total{path=~"/v1/.*",status!~"5.."}[5m])) / sum(rate(http_requests_total{path=~"/v1/.*"}[5m]))` | `page`: 14.4x 번레이트(`error > 7.2%`, `15m` AND `5m`, `for: 1m`) |
| **응답 지연 SLO** | **p95 <= 500ms** *(모델 경유 <= 800ms, 캐시 <= 100ms)* | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{path="/v1/chat/completions"}[5m])))` | `ticket`: `p95 > 0.5s`, `for: 3m` |
| **예산·가용성 보호** | 미청구 호출 0건, 노드 다운 즉시 감지 | `up{job="modelport-gateway"} == 0` / `increase(modelport_db_errors_total{stage=~"auth\|reserve"}[5m]) > 0` | `page`: `for: 1m` (`ModelPortGatewayDown`, `ModelPortDBFailClosed`) |
| **보안(S4) 경보** | PII 유출 0건, 유출 키 3분 내 탐지 | `sum by (dept) (increase(modelport_pii_blocked_total[5m])) > 10` / `increase(modelport_auth_failures_total[5m]) > 20` | `page`(`ModelPortPIIBlockSpike`) / `ticket`(`ModelPortAuthFailureSpike`), `for: 1m` |
| **FinOps·우회 경보** | 예산 90% 예고, Redis 장애 감지 | `modelport_dept_budget_ratio > 0.9` / `increase(modelport_redis_errors_total[5m]) > 0` / `increase(modelport_fallback_total[5m]) > 5` | `ticket`: 예산 예고 `5m`, Redis 우회 `1m`, 폴백 급증 `2m` |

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

### 4.4 PostgreSQL 백업 · 복원 실측 (W14 RPO / RTO 및 변조 차단 검증)
`scripts/backup.sh`는 `pg_dump --no-owner --format=plain | gzip -9`로 일관성 스냅샷을 생성하고 테이블별 행 수와 바이트 정렬 `sha256` 내용 해시를 `.sql.gz`/`.sha256`/`.meta`로 기록한다. `scripts/restore.sh`는 DB를 건드리기 전에 `sha256sum -c`·`gzip -t`를 선검증해 변조 아티팩트를 **`exit 2`**로 즉시 거부하며, 복원 후 `COPY ... TO STDOUT | LC_ALL=C sort | sha256sum` 해시를 100% 대조한다.

| 검증 항목 | 목표 / 기대 동작 | Solid Cloud 실측 결과 (`evidence/s1_backup_restore.log`) |
|---|---|---|
| 백업 아티팩트 생성 (`backup.sh`) | `.sql.gz` + `.sha256` + `.meta` (`chmod 600`) | **`modelport-20261208T154038Z.sql.gz` (`263,499 B`)**, `api_keys:5, audit_logs:7100, departments:4` |
| 실측 `RPO` (`T0 - backup_utc`) | **설계 크론 RPO `<= 15분`** (`/etc/cron.d/modelport-backup` 자동 설치) | **카나리 실측 `2초` (`15:40:40Z - 15:40:38Z`)** — 백업 직후 삽입한 카나리 1행만 제외됨 확인 *(실운영 최악 RPO는 15분 크론 주기 기준)* |
| 실측 `RTO` (`T1 - T0`) | `<= 5분` 이내 신규 DB 복원·검증 완료 | **`2초` (`15:40:42Z - 15:40:40Z`)** |
| 테이블 행 수 & 내용 해시 대조 | 3개 테이블 행 수·SHA-256 해시 100% `OK` | **`api_keys` (5/5 `532b1bbc68be`), `audit_logs` (7100/7100 `82bb89e71cb0`), `departments` (4/4 `cd5112d433a4`) — `PASS`** |
| 부정 테스트 (덤프 6바이트 변조) | `CHECKSUM MISMATCH` 출력 후 **`exit 2`** | **`CHECKSUM MISMATCH — backup is corrupt or tampered; aborting` → `tamper_exit_code=2` (PASS)** |

---

## 5. 보안 · DevSecOps (배점 10점)

### 5.1 5계층 심층 방어 (Defense in Depth)
| 계층 | 보안 통제 메커니즘 | 구현 위치 |
|---|---|---|
| **1. 경계 네트워크** | Virtual Router Ingress VPN(`10.8.0.0/24`) 한정, `5432/6379` 외부 포워딩 금지, Egress `80/443/53/ICMP` 화이트리스트 | `terraform/network.tf` |
| **2. 호스트 & 동-서망** | 전 VM `ufw` 기본 거부 + `network_mode: host`(Docker 우회 차단), `99-modelport-hardening.conf` SSH 키 전용·Root 차단 | `terraform/templates/cloud-init.tftpl`, `docker-compose.*.yml` |
| **3. L7 엣지(Nginx)** | TLS 1.2/1.3, `server_tokens off`, `client_max_body_size 64k`, `limit_req`(`mp_api` 100r/s, `mp_admin` 5r/s), `/metrics` 외부 `404`, 보안 응답 헤더(`nosniff`, `DENY`, `no-referrer`) | `config/nginx/nginx.conf` |
| **4. 애플리케이션·컨테이너** | SHA-256 키 인증, 선행 PII 7종 차단(원문 미저장), 해시 기반 엄격 CSP 콘솔(인라인 `style` 0건), 비루트 `USER 10001:10001`, `read_only`, `cap_drop: ALL`, `no-new-privileges` | `app/gateway/*`, `app/gateway/Dockerfile` |
| **5. 데이터·감사 원장** | PostgreSQL `scram-sha-256`, `log_statement=none`, 최소 권한 `modelport_app`(`audit_logs` `INSERT/SELECT` 전용 — `UPDATE/DELETE` 불가), Redis `requirepass` + `FLUSHALL`/`CONFIG` 명령 비활성화 | `docker-compose.data.yml`, `app/gateway/sql/02-app-role.sh` |

### 5.2 DevSecOps CI 파이프라인 및 Policy as Code (OPA) 실증
모든 코드 푸시와 PR마다 GitHub Actions(`.github/workflows/ci.yml`)가 **4개 독립 잡**(시크릿 스캔 · Terraform/TFLint/Blocking Trivy/OPA/Promtool · SQLite 단위/하드닝 테스트 · **실 PostgreSQL 16 동시성 통합 테스트**)을 자동 실행하며, 실제 인프라 변경(`terraform apply`)은 사람이 `plan` 결과를 검토한 뒤 OpenVPN 환경에서 수동 승인 실행하는 원칙을 지킨다.

![DevSecOps CI/CD 및 AIOps 흐름](diagrams/devsecops-cicd.svg)

실제 Public GitHub 저장소 최신 CI 실행(**Run `#48130467548`**, 증빙 로그 `evidence/ci_opa_devsecops.txt`)에서 모든 차단형 보안·품질·동시성 게이트가 녹색 통과했다.

| CI 잡 / 보안 게이트 | 도구 및 버전 | 실행 결과 |
|---|---|---|
| **시크릿 스캔** | `gitleaks/gitleaks-action@v2` (`fetch-depth: 0`) | **PASS** — 전체 Git 이력 `no leaks found` (SARIF 업로드) |
| **IaC 포맷·문법·린트** | `Terraform 1.9.8`, `TFLint v0.54.0` (`--recursive`) | **PASS** — `fmt -check`, `validate`, `tflint` 오류·경고 0건 |
| **차단형 IaC·앱·Compose 스캔** | `aquasecurity/trivy-action@v0.35.0` (**`exit-code: "1"`**) | **PASS** — `terraform/`, `app/`, `docker-compose.yml` HIGH/CRITICAL 취약점 **0건(차단형 게이트)** |
| **Policy as Code (OPA)** | `Conftest v0.56.0` + `policy/terraform.rego` (**화이트리스트 강화**) | **PASS** — `R1`(전 포트 `0.0.0.0/0` 금지)·`R2`(`{22, 443, 3000}` 화이트리스트)·`R5`(Egress `80/443/53` 화이트리스트): 정상 **6/6 PASS** + 위반 **5/5 차단** |
| **Prometheus 알림 검증** | `promtool v2.55.1` (`check rules` + `test rules`) | **PASS** — 18개 알림 규칙 문법 및 단위 시나리오 검증 통과 |
| **단위·하드닝·HITL 테스트 (SQLite)** | `pytest 9.2.0` (Python 3.12, Ubuntu) | **PASS** — **70 passed, 0 failed** |
| **실 PostgreSQL 16 동시성·RBAC** | `postgres:16-alpine` + `02-app-role.sh`(`modelport_app`) | **PASS** — **2 passed** (`FOR UPDATE` 20스레드 · `DELETE audit_logs` 거부 · 월 롤오버 · 회수 후 지연 정산 · 원자적 멱등성 · 유예 키 교체) |

> **증빙 투명성 고지**: `evidence/vm_hardening_ufw_sshd.log`와 `evidence/grafana_ax_portal_overview.png`는 Solid Cloud 4-VM `terraform destroy` 이전에 실환경에서 직접 채집한 원본 아티팩트입니다. 이후 3-AI 레드팀 감사에서 포착된 개선점(`cloud-init.tftpl`의 `22/3000` CIDR 축소, Grafana 번레이트 패널 `or vector(0)` 보강, `02-app-role.sh` 최소권한 확장)은 모두 코드·IaC·CI에 반영 및 검증 완료되었으나, 실환경 4-VM은 미사용 자원 정리 원칙에 따라 재기동하지 않았음을 투명하게 명시합니다.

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
- **라이선스·출처 고지**: `THIRD_PARTY.md`에 모든 Python 패키지(12종), 컨테이너 이미지(8종, `docker-compose.*.yml` 핀 버전 100% 일치), IaC/보안 도구(6종)의 버전·라이선스·공식 업스트림 URL과 수업 참고 레포(`dku-infra-course/lab1`) 출처를 명시했다.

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

- **3단계 권한 하네스 (`.claude/settings.json`)**:
  - `deny`: `Read/Edit/Write` 대상에서 `terraform.tfvars`, `**/*.tfstate*`, `.env`, `*.pem`, `*.key` 원천 차단, `rm -rf`·`git push --force` 차단.
  - `ask`: `terraform apply`, `terraform destroy`, `git push` 등 상태 변경·파괴적 명령은 반드시 사용자 명시 승인 후 실행.
  - `allow`: `terraform fmt/validate/plan`, `pytest`, `trivy`, `conftest`, `gitleaks` 등 읽기·검증 명령 자동 허용.

### 6.2 AI 결과물 검증 절차 및 실제 AI 오류 포착·교정 사례 (총 10건)
모든 AI 산출물은 ① 과제 안내서·W03~W14 교안 원문 대조 → ② 자동 게이트(`pytest`, Blocking `trivy`, `gitleaks`, `promtool`, `nginx -t`, `conftest`) → ③ Solid Cloud 실환경 검증 및 **3개 독립 AI 레드팀 교차 공격**으로 검증했으며, 그 과정에서 **AI가 실제로 틀렸거나 누락했던 10건의 약점**을 포착·교정했다(`ai-log.md` 전문 수록).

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

---

## 7. 창의 · 상용화 · FinOps 경제성 (배점 7점)

### 7.1 FinOps 월간·사용자당 비용 및 손익분기 민감도 분석
단순히 "캐시를 쓰면 빨라진다"에 그치지 않고, **4-VM 인프라 고정비(`$128/월`)를 투자했을 때 어느 캐시 적중률부터 순절감(ROI 양전환)이 발생하는지**를 수학적 민감도 모델(`scripts/analyze_finops.py`, `docs/finops_analysis.md`)로 정량화했다.

- **가정 조건 (100% 합성 단가표)**: 임직원 5,000명(DAU 2,500명 × 20회 × 22영업일 = **월 1,100,000건**), 요청당 평균 1,200 tokens(총 `1,320M tokens/월`), Frontier `$3.00/1M`, sLLM `$0.40/1M`, sLLM 오프로딩 15%(*코드 내 `SOFT_BUDGET_DOWNGRADE=true` 80% Soft-Cap 정책 다운그레이드 + 장애 폴백 + 경량 모델 직접 선택으로 구현*), 4-VM 클라우드 고정비 `$128.00/월`. *(Redis 256MB/TTL 600s 기준 10분 워킹셋 `~4~10MB`로 메모리 여유 충분.)*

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

### 8.1 시나리오 S1 — 3중 복합 장애 대응 (`edge-app-1` 중단 + `mock-frontier 503` + `Redis` 중단)
- **장애 상황 및 계측 방식**: 피크 부하 중 ① `edge-app-1` Nginx·Keepalived 중단, ② `mock-frontier` `force_503=true` 주입, ③ `data-core-1` Redis 중단을 순차 주입한다. W14 표준에 따라 VM/노드 중단 구간은 Prometheus 5xx가 아니라 **`curl 000`(연결 실패)**로 포착해야 하므로, 외부 1초 프로브(`scripts/verify_s1_curl_probe.sh`)로 첫 `000` 시각(감지)과 마지막 `000` 직후 `200` 복귀 시각(완화)을 초 단위로 계측한다.
- **원인 3분류 (Trigger · Latent · Amplifying)**:
  - **트리거(Trigger)**: ① `edge-app-1` 중단, ② `mock-frontier` 503 장애, ③ `data-core-1` Redis 컨테이너 중지.
  - **잠재(Latent)**: 단일 Edge 구성 시 우회 경로 부재; `/healthz`에 외부 의존성(Redis/DB)이 묶여 있으면 캐시 장애만으로 정상 앱까지 연쇄 다운될 잠재 위험.
  - **증폭(Amplifying)**: 피크 부하 상태에서 `redis-py` 기본 재시도(요청당 ~7.6초 지연)가 겹치면 워커 풀이 고갈되어 전체 `p95`와 `5xx`가 폭증함 *(로컬 단위 테스트 사례 #3에서 사전 교정)*.

| S1 개선 전후 정량 비교 | 개선 전 (단일 노드 · 폴백/서킷브레이커 없음) | 개선 후 (Solid Cloud 실측: Keepalived VIP · sLLM 폴백 · 5s 서킷브레이커) | 검증 근거 |
|---|---:|---:|---|
| 노드 중단 시 감지→완화 (`curl 000` → `200`) | 수동 복구 전까지 전면 중단 | **`2초`** (`t+8s HTTP 000` → `t+10s edge-app-2 200`, `44/45` 성공 = `97.8%`) | `evidence/s1_curl_probe.log` |
| `mock-frontier 503` 구간 요청 성공률 | `0%` (전량 `502/503`) | **`100%`** (`200 OK`, `fallback=true`, `model=sllm`, 비용 `$0.000237 → $0.0000212`) | `evidence/s1_app_redis_drill.log` |
| Redis 중단 시 응답 상태 및 지연 | `~7.6s` 지연(기본 재시도) 또는 오류 | **`200 OK` (`Cache: BYPASS`)**, 로컬 Fail-Fast `<= 0.25s`, `ModelPortRedisDegraded` 발화 | `evidence/s1_app_redis_drill.log` · `prometheus_alerts_snapshot.txt` |
| PostgreSQL 중단 시 무과금 호출 건수 | — | **`0건`** (Fail-Closed `503`) | `test_db_down_fail_closed_503` |

- **S1 실측 타임라인 요약 (`2026-12-08 UTC / 12-09 KST`)**: `15:38:43Z(T+00s)` 외부 1초 프로브 개시 → `15:38:51Z(T+08s)` `edge-app-1` 중단·첫 `curl 000` 감지 → **`15:38:53Z(T+10s)` `edge-app-2` VIP 승격·`200 OK` 복귀(완화 `2초`)** → `15:39:08Z(T+25s)` `edge-app-1` 재합류 → `15:39:38Z(T+55s)` `frontier 503` 주입·`sllm` 자동 폴백 `200` 확인 → `15:39:39Z(T+56s)` Redis 중지·`BYPASS 200` 및 경보 발화 확인 → `15:40:38Z~42Z` 백업/복원 `RPO 2s / RTO 2s` 검증.
- **후속 조치(Action Items)**: **P0** Keepalived `vrrp_script` + Nginx `proxy_next_upstream` + sLLM 1회 폴백 운영 고정(**실측 완료**) · **P1** `backup.sh`/`restore.sh` 정기 백업 크론 및 RPO/RTO 검증(**실측 완료**) · **P2** 상용 확장 시 Patroni PG 이중화 도입.

![Grafana 5섹션 27패널 AX 포털 — S1 장애 내성(frontier force_503 주입 스파이크 · Redis errors BYPASS · 4-VM 실시간 CPU) 실측 캡처](../evidence/grafana_ax_portal_infra.png)

### 8.2 시나리오 S4 — 보안 사고 대응 (유출 키 악용 · PII 대량 전송 · 비인가 Egress 차단)
- **사고 상황 및 공격 재현**: 마케팅팀 더미 API 키(`mp_demo_mkt_...`) 유출을 가정하고, `tests/load/s4_attack.js`(`45s`, 총 `884` 요청)로 ① 유출 키 대량 호출(5 VU), ② 합성 주민번호·전화·이메일·카드·더미키 프롬프트 유출 시도(2 VU), ③ 무작위 키 추측(2 RPS)을 동시 수행했다. `T+20s` 시점에 운영자가 `POST /admin/keys/mkt/rotate`로 키를 즉시 교체하고, 교체 직후 유출 구 키 전량이 **`401 Unauthorized`**로 차단되며 DB·Redis에 PII 원문이 **0건**임을 실증했다. 아울러 `edge-app-1`에서 비인가 외부 포트(TCP 25) 연결이 CloudStack Egress 방화벽에 의해 드롭됨을 실증했다.
- **원인 3분류 (Trigger · Latent · Amplifying)**:
  - **트리거(Trigger)**: 부서 공용 더미 키 유출을 가정한 `s4_attack.js`의 대량 호출 및 PII 포함 프롬프트 반출 시도.
  - **잠재(Latent)**: 초기 데모 키 미교체 상태; Solid Cloud `securitygroupsenabled=false`에서 Docker 기본 포트 게시를 사용할 경우 `ufw`가 우회되어 DB/Redis가 내부망에 과노출될 잠재 위험.
  - **증폭(Amplifying)**: PII 검사가 캐시 뒤에 있거나 Egress 방화벽이 `protocol = all`로 개방되어 있다면 민감 원문이 Redis/로그에 잔존하거나 비인가 포트로 외부 반출되어 피해가 확산됨.

| S4 보안 통제 항목 | 개선 전 (기본 설정) | 개선 후 (ModelPort Lite Solid Cloud 실측) | 검증 근거 |
|---|---|---|---|
| 합성 PII 7종 패턴 차단율 & 원문 저장 | `0%` (업스트림 그대로 전달) | **`100%` (PII `200` 통과 0건, DB `422` 206건 메타만 저장, Redis 원문 `0건`)** | `s4_attack_output.log` · `s4_db_zero_raw_prompt.log` |
| 유출 키 폐기·교체 소요 시간 | 수동 환경변수 교체·재기동 | **`/rotate` 호출 `< 1초` 내 구 키 `355/355` 전량 `401` (`s4_revoked_key_accepted=0`)** | `evidence/s4_attack_output.log` |
| 무작위 키 추측 차단 & 경보 탐지 | 탐지 불가 | **`100%` `401` 차단**, `ModelPortPIIBlockSpike(page)` · `AuthFailureSpike(ticket)` **`firing`** | `prometheus_alerts_snapshot.txt` · Grafana 캡처 |
| 비인가 Egress & IaC 정책 위반 차단 | `protocol=all` 허용 시 반출 가능 | **HTTPS 443 허용 / TCP 25 실차단(`BLOCKED_OK`) + OPA 화이트리스트 `R1~R5` CI 5/5 차단** | `s4_db_zero_raw_prompt.log` · CI `#48130467548` |
| 감사 원장 위변조 방지 | 일반 계정(`DELETE` 가능) | **`modelport_app` append-only (`INSERT/SELECT`만 허용)** | `app/gateway/sql/02-app-role.sh` |

- **S4 실측 타임라인 요약 (`2026-12-08 UTC / 12-09 KST`)**: `15:39:44Z(T+00s)` `s4_attack.js` 884요청 공격 개시 → `15:39:45Z(T+01s)` PII 5종 패턴 `422` 선행 차단(원문 미에코 100%) → **`15:40:04Z(T+20s)` `/admin/keys/mkt/rotate` 실행(`200`)** → **`15:40:05Z(T+21s)` `< 1초` 만에 구 키 `355/355` 전량 `401` 차단** *(유예구간 `[20s, 23s]`의 PII 12건도 1단계 `401`로 즉시 차단되어 `200` 통과 0건)* → `15:40:29Z(T+45s)` Prometheus `ModelPortPIIBlockSpike`/`AuthFailureSpike` `firing` 확인 → `15:40:35Z` DB `audit_logs` `422` 206건(원문 컬럼 부재), Redis PII 원문 `0건`, Egress TCP 25 차단 확인.
- **후속 조치(Action Items)**: **P0** 배포 직후 데모 키 일괄 로테이션 런북 적용(**실측 완료**) · **P0** GitHub Actions `Gitleaks + Blocking Trivy + OPA 화이트리스트 + Promtool` 필수 게이트 유지(**완료**) · **P0(레드팀 사후 교정)** S4 실측 로그에서 `card 140건`으로 과집계된 원인이 `s4_attack.js`의 `Math.random()` 16자리 소수점이 기존 `\d{16}` 패턴에 오탐 매칭된 것임을 규명하고, `pii.py`에 **Luhn 체크섬 + 소수점/연속숫자 배제(`(?<![\d.])`)**를 적용하고 `s4_attack.js`를 영숫자 토큰(`.toString(36)`) 및 `ROTATE_AT` 즉시 기준으로 교정 완료(`test_redteam_hardening.py` 검증).

![Grafana 5섹션 27패널 AX 포털 — FinOps 부서별 예산·캐시 적중·토큰 절감 및 S4 보안 가드레일(PII 5종 차단 · 401 인증 실패 급증) 실측 캡처](../evidence/grafana_ax_portal_security.png)

---

## 부록 — 제출물 구성, 재현 명령어 및 참고 출처

### A.1 Public GitHub 저장소 및 제출물 구조
- **Public GitHub URL**: `https://github.com/Suya020504/modelport-lite` (`main` 브랜치, Gitleaks 0 leaks)
- **제출 아카이브 핵심 구조** (`scripts/package_submission.ps1`로 민감 파일 0건 감사 후 자동 패키징):
  - `REPORT.md`, `REPORT.pdf` (1:1 동일 내용), `README.md`, `SPEC.md`, `CLAUDE.md`, `AGENTS.md`, `ai-log.md`, `THIRD_PARTY.md`, `docs/ADR.md`, `docs/INTERVIEW_FAQ.md`
  - `.claude/settings.json`, `.github/workflows/ci.yml`, `terraform/` (`tfvars`/`tfstate` 제외), `policy/`, `app/`, `config/`, `docker-compose*.yml`, `scripts/`, `tests/`, `docs/`, `scenarios/`, `evidence/`

### A.2 제3자(조교/평가자) 재현 실행 순서
```bash
# 1. 로컬 단위·동시성·보안·PydanticAI HITL 테스트 (70/70 PASS, 실 PG16 modelport_app CI 2/2 PASS)
pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python -m pytest -v

# 2. FinOps 민감도 분석 재실행
python scripts/analyze_finops.py --out docs/finops_analysis.md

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
