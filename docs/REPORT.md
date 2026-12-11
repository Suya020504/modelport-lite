# ModelPort Lite — 기업 AI 예산 효율화(FinOps) · PII 보안 가드레일 · 5-VM 고가용성 AX 운영 플랫폼 최종 보고서

> **과목**: 단국대학교 2026학년도 2학기 「인프라 설계 및 구축」 최종 개인 과제  
> **대상 클라우드**: Solid Cloud 2.0 (Apache CloudStack, Zone `DKU`, 계정 가용 쿼터 `8 vCPU / 16 GiB`)  
> **최종 제출 구성 (v2)**: **5-VM HA 3계층** (`Medium×3 + Small×2 = 8 vCPU / 16 GiB / 100 GiB`, 격리 사설망 `192.168.10.0/24`, 캠퍼스/VPN 사설 NAT `10.0.1.105`[RFC 1918 비공인 대역], Keepalived VIP `192.168.10.100`, PostgreSQL 16 Primary `.20` → Hot Standby `.21`)  
> **실측 일시 · 정리 상태**: `2026-12-09 12:03 ~ 13:27 UTC` 실환경 전 항목 측정 완료 → `terraform destroy -auto-approve` (`expunge=true`, `41s`, **11/11 클라우드 리소스 영구 반납 · 잔여 State 0개**)  
> **직전 기준선 보존 (v1)**: 4-VM v1 실측(`5 vCPU / 10 GiB`, `NAT 10.0.1.95`, `$128/월`, 커밋 `508118d`, `destroy→apply→readyz 506s`) 원본 12종은 `evidence/4vm_baseline_archive/`에 버전 구분 보존  
> **Public GitHub 저장소**: `https://github.com/Suya020504/modelport-lite`  
> **데이터·보안 원칙**: 본 보고서와 코드의 모든 부서·API 키·프롬프트·토큰 단가는 **100% 합성/모의 값**이며, 실제 개인정보·유료 LLM 과금·실제 인증키는 코드·문서·Git 이력·제출 ZIP 어디에도 포함하지 않았습니다.

---

## 요약 및 채점 항목 매핑 (Executive Summary)

| 항목 | 내용 |
|---|---|
| **프로젝트 한 줄 정의** | 전사 생성형 AI 도입 시 발생하는 **예산 폭주(FinOps)·개인정보(PII) 유출·서버/모델/DB 장애**를 5단계 검문소 AI Gateway(OpenAI SSE · PydanticAI HITL 포함)와 Grafana 5섹션 29지표 패널(총 34블록) AX 운영 포털로 통제하고, **Solid Cloud 5-VM HA(Edge 2대 + PostgreSQL 16 Primary/Standby 2대 + Ops 1대)** IaC 환경에서 정량 실증하는 플랫폼 |
| **제출 인프라 규모 (v2)** | **5-VM HA** (`edge-app-1/2` `Medium 2C/4G × 2` + `data-core-1/2` `Small 1C/2G × 2` + `model-ops-1` `Medium 2C/4G × 1` = **`8 vCPU / 16 GiB / 100 GiB`**), 격리망 `192.168.10.0/24`, 캠퍼스 NAT `10.0.1.105`, Keepalived VIP `192.168.10.100` |
| **핵심 우선순위** | **1순위: 보안·규제** (캐시 선행 PII `422` 차단·원문 미저장, 5-VM `ufw` 망분리, OPA/Trivy/Gitleaks) · **2순위: 비용 효율(FinOps)** (동시성 안전 예산 예약, Redis 정확 캐시 `$0`, sLLM 폴백) · **보조: 가용성(30일 SLO 목표 99.5%)** |
| **FinOps 경제성 (모의)** | 5,000명·월 110만 건·캐시 적중률 35%(실측 `34.39%`)·미스 분모 sLLM 15% 가정 시 기준 월 API 비용 `$3,960.00` → **5-VM HA 인프라 고정비(`$202/월`) 포함 월 `$2,441.38` (월 `$1,518.62` / 38.3% 순절감, 임직원 1인당 월 `$0.488`, 손익분기 `5.10%`)** *(보존된 v1 4-VM `$128/월` 대비 `+$74/월` 투자로 Edge 2C 상향 + PG16 Hot Standby 확보)* |
| **자동 검증 통과 현황** | GitHub Actions DevSecOps CI **5개 잡 전량 녹색** — **Gitleaks 0 leaks**, **Terraform fmt/validate/tflint v0.54.0/Blocking Trivy Config(`exit-code: 1`) PASS**, **Docker 멀티스테이지 빌드·커밋 SHA 추적·Blocking Trivy Image(`--ignore-unfixed`) PASS**, **OPA 화이트리스트 5-VM 정상 6/6 + 위반 5/5 차단**, **Promtool 21규칙(Fast+Slow Burn) PASS**, **pytest 80/80(콘솔 422 분리·SEED v3 토큰 감사·운영 인사이트 3축·PydanticAI HITL·GPT-6.2-sol·SSE 포함) + 실 PostgreSQL 16(`modelport_app`) CI 2/2 = 총 82건 PASS** |
| **Solid Cloud 5-VM 실측 요약** | **전 항목 실환경 측정 & `terraform destroy` 정리(`11 destroyed`, 잔여 `0`) 완료**: ① W09 `plan -detailed-exitcode = 0 (No changes.)` & 확장 `2` *(빈 상태 재구축 `506s`는 v1 4-VM 보존 수치)*, ② W10 멀티스테이지 `cold 87s → cached 8s (-90.8%)`, ③ W05 `dev MISS 369.3ms → HIT 26.9ms (13.7×, $0) → fin MISS` 격리, ④ **통제 `2×2` 요인 실험**으로 캐시 단독(`avg -29.6% / 단가 -29.8%`) vs 2앱(`p95 -8~10ms`) 분리 + **Open-Model `dropped=0`** + **cgroup v2 CPU 제한(`0.25→1.00`) `4.83× RPS`**, ⑤ **S1 Before(`20s` `HTTP 000`) → After 동시 2중 장애(`Edge+frontier`)**: 내부 VIP `/healthz 55/55`, 채팅 `881/905 (97.35% · HTTP 5xx 0건 / VRRP TCP 리셋 24건 2.65%)`, `396` 폴백 + 분리 Redis `BYPASS`, ⑥ **S4 클린 재실측**: `1,821/1,821` 체크 `100%`, `s4_pii_blocked 330건`(로테이션 전 Step 2 `422` 78건 + 로테이션 후 Step 1 `401` 252건, 카드 오탐 `0건`), `<1s` `990/990` `401`, **`inactive→pending→firing`** 실측 *(Alertmanager 외부 통지 미배치)*, ⑦ **PG16 비동기(async) Primary 중단→`pg_promote` `4s`→무재기동 양 Edge 자동 쓰기 RTO `12s` (`5/5` 카나리 무손실)** + W14 백업/복원 `31,059`행 `RPO 3s / RTO 2s` · 변조 `exit 2` |

#### 버전 구분 투명성 요약 (v1 4-VM 보존 기준선 vs v2 5-VM HA 최종 제출 기준)
| 구분 | v1 4-VM 아카이브 (`evidence/4vm_baseline_archive/`) | v2 5-VM HA 최종 제출 기준 (`evidence/` 루트) |
|---|---|---|
| **실측 일시 · 코드 기준** | `2026-12-08 15:30~15:58 UTC` · 커밋 `508118d` 기준선 | **`2026-12-09 12:03~13:27 UTC` · 5-VM HA + 레드팀/수업 교정 반영본** |
| **VM 구성 · 쿼터 · NAT** | 4대 (`Small×3 + Medium×1 = 5C/10G/80G`) · NAT `10.0.1.95` | **5대 (`Medium×3 + Small×2 = 8C/16G/100G`) · NAT `10.0.1.105`** |
| **DB 고가용성** | `data-core-1` 단일 PG16 + `pg_dump` 복원 | **`data-core-1` Primary → `data-core-2` 비동기(`async`) Hot Standby WAL 복제 + `pg_promote` 무재기동 `12s` 쓰기 복구** |
| **월 고정비 (상용 환산)** | `$128 / 월` (손익분기 `3.23%`, 35% HIT 순절감 `40.2%`) | **`$202 / 월` (손익분기 `5.10%`, 35% HIT 순절감 `38.3%`)** |
| **고유 보존/신규 증빙** | `destroy→apply→/readyz` 전체 Cold Rebuild **`506s`** 원본 보존 | `plan=0` 멱등성 · `2×2` 요인 실험 · Open-Model · CPU 스로틀링 · S1 Before/After 동시 드릴 · S4 클린(카드 오탐 0건 · `pending→firing`) · PG16 `12s` 페일오버 |

| 평가 영역 | 배점 | 본 보고서 장 | 핵심 근거 및 증빙 |
|---|---:|---|---|
| ① 기획·요구사항 | 8 | 1장 | 규모 가정(5,000명/월 110만 건), 우선순위 1·2위, 5대 트레이드오프, 비범위·잔여 한계 선언, FR-01~08 |
| ② 인프라 설계 | 20 | 2장 | 5-VM HA 아키텍처 SVG(사용자/관리 경로·W07 경계 분리), W01 지연 분해 CSV, W02 5-VM 자원 실측, W05 캐시 격리, PG16 스트리밍 복제, Grafana 29패널(13/13 타깃), `docs/ADR.md`(`ADR-001~007`) |
| ③ 구축·재현성 | 12 | 3장 | CloudStack `~> 0.5.0` 5-VM IaC(11/11), 5/5 `00-` SSH + `ufw` 실측, W10 멀티스테이지 `87s→8s`, SEED v3·Lucide 콘솔(`26→12색`)·운영 인사이트 3축·HTTP 422 분리 E2E, `plan=0` 멱등성 + `destroy 41s` + v1 `506s` Cold RTO 보존 |
| ④ 검증·수치 | 15 | 4장 | `pytest 80 + 실 PG16 CI 2 = 82건 PASS`, **110s 합산 vs `2×2` 통제 요인 실험 vs 30일 SLO 미측정 분리**, Open-Model(`dropped=0`), cgroup v2 CPU 스로틀링(`4.83×`), W14 `RPO 3s/RTO 2s` + **PG16 `12s` 무재기동 페일오버** |
| ⑤ 보안·DevSecOps | 10 | 5장 | 5계층 심층방어, W07 암호화 경계 고지, Blocking Trivy Config+Image(`--ignore-unfixed` 근거 명시), OPA 화이트리스트 5-VM `R1~R5`, Promtool 21규칙, 5/5 VM `sshd -T`/`ufw` 실측, `THIRD_PARTY.md` |
| ⑥ AI 활용 | 8 | 6장 | 1파일 1AI 분업, `.claude/settings.json` 개발 통제 + `PydanticAI` 런타임 HITL(세컨드 브레인 연동) 분리, **실제 AI 오류 포착·교정 14건** (`ai-log.md`) |
| ⑦ 창의·상용화 | 7 | 7장 | 5-VM HA(`$202/월`) FinOps 2차원 민감도 SVG 차트·손익분기(`5.10%`), 5만 명(10배) 상용 확장 로드맵, **CPG 정량 예측(Read-Only 뷰)↔LLM 리포팅 2계층 거버넌스(`ADR-007`)** |
| ⑧ 시나리오 대응 | 20 | 8장 | 필수 시나리오 2종(**S1 Before `20s` 중단 → After 동시 20-VU `55/55 healthz`·`396` 폴백 + PG16 `12s` 페일오버** + **S4 클린 `1,821/1,821`·카드 오탐 0건·`inactive→pending→firing`**) W14 7섹션·`5 Whys`·`Terraform diff` 포스트모템 |
| 가산점: GitHub 공개 | +2 | 부록 | Public 저장소(`Suya020504/modelport-lite`), `Gitleaks` 0 leaks, W01~W15 전체 매핑표, 마스킹된 증빙 55종·문서화 |

#### 공식 과제 목표 (①~⑦) 충족 매트릭스
| 과제 핵심 목표 | 구현 경로 및 핵심 설계 | 검증 근거 | 충족 |
|---|---|---|---|
| **목표 1. 문제 정의·요구사항·트레이드오프** | 5,000명 규모 모델링, 보안>FinOps>가용성 우선순위, 5대 트레이드오프, 비범위·잔여 한계 명시 | `REPORT.md` 1장 · `docs/ADR.md` | **충족** |
| **목표 2. 클라우드 3계층 인프라·고가용성 설계** | Solid Cloud **5-VM HA(`8C/16G`)**, Edge 2대 Keepalived/Nginx + PG16 Primary/Standby WAL 복제, `ufw`+`host`, W07 경계 | `docs/diagrams/architecture-5vm.svg` · `REPORT.md` 2장 | **충족** *(Redis/Ops 단일·비동기 복제 한계 명시)* |
| **목표 3. 100% IaC(Terraform)·컨테이너 재현성** | CloudStack `~> 0.5.0` 5-VM 모듈, 멀티스테이지(`87s→8s`), `plan -detailed-exitcode 0`, 확장 `2`, `destroy 41s`, v1 `506s` Cold RTO 보존 | `terraform/` · `terraform_plan_nochange.log` · `docker_multistage_metrics.log` | **충족** |
| **목표 4. 관측성·SLI/SLO·부하·DR 정량 검증** | Prometheus 13타깃·21규칙, Grafana 29패널, **`2×2` 요인 실험 + Open-Model + CPU 스로틀링**, `backup/restore` + PG16 `12s` 페일오버 | `w13_factorial_2x2.log` · `k6_open_model.json` · `w13_cpu_throttling.log` · `pg_replication_failover.log` | **충족** *(30일 SLO 미측정 엄격 분리)* |
| **목표 5. 보안·DevSecOps 자동화 (Shift Left)** | 5계층 방어, 5/5 VM `00-` SSH + VPN `ufw` 실측, Gitleaks·Blocking Trivy Config+Image·OPA `R1~R5`·Promtool 5잡 CI | `.github/workflows/ci.yml` · `vm_hardening_ufw_sshd.log` | **충족** |
| **목표 6. AI 활용 통제 및 검증·교정 역량** | 1파일 1AI 분업, `.claude/settings.json` 3단 하네스 + `PydanticAI` HITL 승인(세컨드 브레인 연동), AI 오류 교정 **14건** | `ai-log.md` · `app/gateway/agent.py` · `REPORT.md` 6장 | **충족** |
| **목표 7. 시나리오(S1·S4) 포스트모템 & 상용화** | S1 Before/After 동시 복합 장애 + PG16 페일오버, S4 클린(`0` 오탐·`pending→firing`), 5-VM `$202/월` FinOps 차트, 5만 명 로드맵 | `scenarios/S1·S4` · `diagrams/finops-sensitivity.svg` | **충족** *(Alertmanager 외부 통지·선점 Failback 한계 명시)* |

---

## 1. 기획 · 요구사항 (배점 8점)

### 1.1 문제 정의와 프로젝트 목표
기업이 전사에 생성형 AI(상용 대형 LLM 및 사내 경량 sLLM)를 도입할 때, 부서별로 외부 API 키를 개별 발급해 사용하면 세 가지 구조적 운영 문제가 즉시 발생한다.

1. **예산 폭주(FinOps 부재)**: 반복 질의(사내 규정·보고서 템플릿 등)가 매번 고단가 상용 모델로 전송되고, 동시 요청 폭주 시 부서별 월 예산 한도를 초과 결제하는 사고가 발생한다.
2. **개인정보·기밀(PII) 외부 유출**: 임직원이 주민등록번호·전화번호·이메일·카드번호·사내 API 키가 포함된 문서를 프롬프트에 그대로 붙여 넣어 외부 모델이나 사내 캐시·로그에 잔존시키는 규제 위반이 발생한다.
3. **가용성 붕괴와 관측 사각지대**: 단일 게이트웨이 서버·단일 DB·상용 AI 업스트림의 장애가 곧바로 전사 업무 중단으로 이어지며, 사고 발생 시 부서별 사용량·차단 이력을 추적할 감사 원장이 부재하다.

**ModelPort Lite**는 이 세 가지 문제를 해결하기 위해 모든 AI 트래픽을 단일 중앙 검문소(AI Gateway)로 경유시키고, Solid Cloud **5-VM HA 3계층 IaC 인프라** 위에서 **보안 차단 → 부서 격리 정확 캐시 → 동시성 안전 예산 선점 → 자동 폴백 → append-only 감사·관제 → PostgreSQL 16 스트리밍 복제 복구** 전 과정을 정량 수치로 실증하는 AX 운영 플랫폼이다.

### 1.2 타깃 고객과 페르소나
| 페르소나 | 소속/역할 | 핵심 고민 (Pain Point) | ModelPort Lite 제공 가치 |
|---|---|---|---|
| **AX/클라우드 운영자** | 중견·대기업 AX 추진팀, 인프라 운영팀 | 부서별 AI 지출 예측 불가, 서버/DB/모델 장애 시 수동 대응 한계 | 부서 월 예산 강제(`429`), Grafana 5섹션 29패널 AX 관제 포털, VIP·sLLM·PG16 Standby 복구 |
| **정보보안·DevSecOps 담당자** | 보안팀, 플랫폼 보안 엔지니어 | 프롬프트 내 민감정보 유출, 유출 키 즉각 회수 불가, IaC 설정 실수 | 캐시 선행 PII `422` 차단(원문 미저장), 즉시 키 로테이션(`/rotate`), OPA·Trivy·Gitleaks CI 게이트 |
| **사내 실사용자** | 마케팅·R&D·재무·HR 임직원 (5,000명 가정) | 상용 AI 장애 시 업무 중단, 반복 업무 질의의 잦은 응답 지연 | Edge 2대 이중화 + `frontier` 장애 시 `sllm` 1회 자동 폴백 + 캐시 초고속(`HIT $0`) 응답 |

### 1.3 규모 가정 및 트래픽·비용 산정 근거
| 항목 | 설정 수치 | 산정 근거 및 모델링 기준 |
|---|---:|---|
| 전사 임직원 / 일 활성 사용자(DAU) | **5,000명 / 2,500명 (50%)** | 전사 AX 확산 단계 중견·대기업 기준 |
| 1인당 일 평균 AI 질의 수 | **20회 / 일** | 일 **50,000건**, 월(22영업일) **1,100,000건** |
| 평균 처리량 / 피크 집중(10~15배) | 평시 `1.74~10 RPS` / **상용 목표 피크 `50~150 RPS`** | 출근(09~10시)·보고 마감 집중 모델링 *(5-VM 실습 실측: 110s Closed `32.03 RPS`, Open-Model 피크 **`55 req/s` `0 dropped`**, 캐시 CPU-bound 단일 게이트웨이 `221.69 RPS`)* |
| 부서 모델링 / 실습 시드 | 사업모델 10개 부서 / **실습 시드 4개 부서**(`mkt/dev/fin/hr`) | 핵심 시나리오(정상·반복·예산폭주·키유출) 재현을 위해 4개 대표 부서로 시드 구성 |
| 부서 내 반복 질의 비율 | **35% (사업 모델)** / **`34.39%` (5-VM 실측)** | 사내 규정·공통 보고서 양식·FAQ 반복 질의 가정 (`0% / 20% / 35% / 50%` 민감도 분석 병행) |
| 모의 토큰 단가 *(합성 단가표)* | Frontier **`$3.00 / 1M`**, sLLM **`$0.40 / 1M`** | 상용 대형 모델 대비 사내 경량 모델 7.5배 단가 격차 모델링 (평균 `1,200 tokens/req`) |
| 동급 **5-VM HA** 클라우드 고정비 *(가정)* | **`$202 / 월`** *(v1 4-VM `$128/월` 보존)* | 상용 클라우드(NCP/AWS) `Medium(2C/4G)×3 ($144)` + `Small(1C/2G)×2 ($48)` + `100GB SSD ($10)` 환산치 |

### 1.4 우선순위 및 5대 아키텍처 트레이드오프
본 설계는 **1순위 보안·규제**, **2순위 비용 효율(FinOps)**, **보조 목표 가용성(30일 SLO 목표 99.5%)**으로 우선순위를 명확히 고정했으며, 상충하는 요구사항에 대해 다음 다섯 가지 트레이드오프를 의도적으로 선택했다.

| 의사결정 축 | 채택한 설계 | 의도적으로 양보한 것 (Trade-off) | 선택 근거 |
|---|---|---|---|
| **보안 vs 응답 지연** | PII 검사·예산 예약을 모델 호출 전 동기 실행(DB 장애 시 Fail-Closed `503`) | 요청당 수 ms 오버헤드 추가, DB 중단 시 호출 차단 | 기밀 유출·무제한 과금 방지가 최우선; 평균 지연은 Redis 캐시 적중(`HIT`)으로 상쇄 |
| **캐시 범위 vs 신뢰성** | `dept:model:policy_ver:sha256` **정확일치 해시 캐시** | 유사 표현에 대한 벡터 시맨틱 캐시 적중 포기 | 벡터 DB 추가 비용·오답 재사용·타 부서 기밀 교차 노출을 원천 차단 |
| **PG16 비동기 복제+수동 승격 vs 동기/Patroni** | **`data-core-1/2` PG16 비동기 스트리밍 복제 + `pg_promote()` + `psycopg 3` `target_session_attrs=read-write` 무재기동 복구** | 무인 자동 승격(Patroni/etcd) 및 동기 복제(`synchronous_commit=on`) 쓰기 지연 비용 미도입 | 학생 쿼터(`8 vCPU / 16 GiB`, OPA `R4 <= 5 VMs`) 내에서 쓰기 지연 증가 없이 **`4s` 승격 · `12s` 무재기동 쓰기 복구** 실증; 비동기 복제의 미복제 WAL 손실 가능성은 정직하게 명시 |
| **오케스트레이션 vs 재현성** | **Terraform(CloudStack) + Docker Compose(`network_mode: host`)** | Kubernetes 오토스케일링(HPA) 제외 | Solid Cloud `securitygroupsenabled=false` 환경에서 `ufw` 망분리 보존 및 IaC 재현성 극대화 |
| **다중 서버 분할 vs 운영 복잡도 (W01)** | **5-VM 역할 분리(Edge×2 · Data Primary/Standby×2 · Ops×1)** | VM 간 동-서 `ufw`·WAL 복제·로그 분산 등 운영 복잡도 증가 | 장애 영향 반경(Blast Radius) 축소 — Edge 중단·PG Primary 중단 시에도 잔여 노드 및 `model-ops-1` 관측 계층 유지 |

### 1.5 검증 범위와 정직한 한계 선언 (Non-Goals & Residual Limits)
- **입증하는 범위**: 합성 트래픽·모의 업스트림(`mock-frontier`, `mock-sllm`)·합성 단가표 환경에서의 PII 7종 패턴 차단율(소수점 오탐 0건), 20스레드 동시성 예산 불변식(`spent + reserved <= monthly_budget_usd`), Redis 캐시 vs 앱 수평 확장(`2×2` 통제 실험) 개별 기여도, Open-Model(`dropped=0`) 및 cgroup v2 CPU 스로틀링, Edge/Upstream/Redis/PG16 Primary 4계층 장애 복구, `pg_dump` 백업·복원 RPO/RTO, Terraform IaC 멱등성·재현성 및 DevSecOps 5잡 자동 게이트.
- **정직하게 공개하는 잔여 한계 (과장 금지 — "Zero-SPOF" 표기 배제)**:
  1. **Redis 7 단일 노드(`data-core-1`)**: 8 vCPU 쿼터 한도 내 단일 배치이며, 장애 시 5초 서킷브레이커로 `Cache: BYPASS`(`HTTP 200`, 로컬 `<= 0.25s`) 무중단 우회한다.
  2. **`model-ops-1` 단일 관측·모의 호스트**: 실험용 Mock LLM·Prometheus·Grafana 호스트로 단일 운영된다.
  3. **PostgreSQL 비동기 복제(`async`) + 수동 `pg_promote()`**: 본 실측에서는 `replay_lag_bytes=0` 상태에서 `5/5` 사전 카나리 무손실(`acknowledged_writes_lost_in_trial = 0`)을 확인했으나, 네트워크 단절·디스크 급사 시 미전송 WAL 손실 가능성을 완전히 배제할 수 없다.
  4. **30일 가용성 SLO 미측정 & Alertmanager 미배치**: 단기 부하 시험(`110s` `0/3,556`건)과 30일 누적 SLO `99.5%`(미측정)는 엄격히 분리하며, 경보 검증 범위는 Prometheus `PENDING→FIRING` 및 Grafana 시각화까지이다.
  5. **정규식 PII 경계 & 실제 유료 LLM 비범위**: 비정형 자연어 문맥 기밀·Base64 인코딩은 상용 Stage 2.5 NER/DLP 확장 대상이며, 보고서 FinOps·부하 수치는 합성 단가표·모의 업스트림 기준 실증이다.

### 1.6 핵심 기능 요구사항 (FR-01 ~ FR-08)
| ID | 기능명 | 핵심 수락 기준 | 구현 파일 및 자동 검증 |
|---|---|---|---|
| **FR-01** | 부서 API 키 인증 | `X-API-Key` / `Authorization: Bearer` SHA-256 해시 대조(평문 키 DB 미저장), 본문 파싱 전 무효/폐기 키 `401` 반환 | `app/gateway/main.py`, `test_auth_runs_before_body_validation` |
| **FR-02** | 선행·양방향 PII 가드레일 | 길이 상한 선검사(ReDoS 방지) 후 캐시 조회보다 먼저 실행. NFKC/Zero-width/유니코드 하이픈 정규화 + 주민번호·전화(`+82` 포함)·이메일·**Luhn 15/16자리 카드(소수점 배제)**·더미키 `422` 차단(원문 저장 0건) + 업스트림 응답 `redact_pii()` 출력 마스킹 | `app/gateway/pii.py`, `test_pii.py`, `test_redteam_hardening.py` |
| **FR-03** | 부서 격리 Redis 캐시 | `mp:v1:{dept}:{model}:{policy_ver}:{sha256}` TTL 600s(`maxmemory 256mb`), 적중 시 `$0`·`X-ModelPort-Cache: HIT`, 타 부서 `MISS` 격리, 장애 시 5초 서킷브레이커 `BYPASS`(`<= 0.25s`) | `app/gateway/cache.py`, `test_cache.py`, `w05_cache_miss_vs_hit.log` |
| **FR-04** | 동시성 안전 예산 제어 | `SELECT ... FOR UPDATE` + DB `CHECK(spent + reserved <= monthly_budget_usd)` + UTC 월 롤오버 + `budget_reservations` TTL 회수 + 원자적 `Idempotency-Key` (`409`/`422`) + 80% Soft-Cap `sllm` 다운그레이드 + **`psycopg 3` `target_session_attrs=read-write` 다중 호스트 Primary 자동 탐색**, DB 장애 시 Fail-Closed(`503`) | `app/gateway/store.py`, `sql/init.sql`, `tests/integration/test_postgres_concurrency.py`, `pg_replication_failover.log` |
| **FR-05** | 모의·실 AI 호출·SSE·자동 폴백 | OpenAI `messages[]`/`prompt` + 보안 우선 SSE 스트리밍(`stream=true`) 지원, `frontier` 장애 시 `sllm` 1회 자동 폴백(`fallback=true`, 캐시 미저장), 양쪽 실패 시 예약금 해제 후 `502` | `app/gateway/upstream.py`, `app/gateway/main.py`, `test_agent_and_usage.py` |
| **FR-06** | 관리자 운영·키 교체·HITL | `X-Admin-Key` 보호: `/admin/summary`, `/admin/keys/{dept}/rotate`(즉시 폐기 + 선택적 `grace_seconds`), `/admin/reap-reservations`, `/admin/upstream-fault`, `/admin/agent/diagnose`·`/decide` (`PydanticAI` HITL) | `app/gateway/main.py`, `app/gateway/agent.py`, `test_agent_and_usage.py` |
| **FR-07** | 운영 콘솔 & AX 포털 | 해시 기반 엄격 CSP 단일 HTML v6 콘솔(`GET /`): **`/readyz` 실제 `backends` 배지 자동 표기**, **HTTP 422 `error.type`별 분리**(`pii_detected` vs `idempotency_payload_mismatch` vs unknown), `s4_db_zero_raw_prompt.log` 감사 근거 연결 + Grafana 5섹션 29패널 AX 포털 | `console.html`, `modelport-ax-portal.json`, `test_redteam_hardening.py` |
| **FR-08** | W14 백업·복원 및 비동기 스트리밍 복제 | `backup.sh`/`restore.sh`(체크섬 선검증·변조 `exit 2`·5테이블 SHA-256 해시·15분 크론) + `data-core-2` PG16 비동기(`async`) Hot Standby(`pg_basebackup -Fp -Xs -R`) 및 수동 `pg_promote()` 복구 | `scripts/backup.sh`·`restore.sh`, `docker-compose.data-standby.yml`, `pg_replication_failover.log` |

---

## 2. 인프라 설계 (배점 20점)

### 2.1 Solid Cloud 5-VM HA 3계층 아키텍처 (`8 vCPU / 16 GiB / 100 GiB`)
Solid Cloud 2.0(Apache CloudStack, Zone `DKU`, 계정 가용 한도 `8 vCPU / 16 GiB`)의 자원을 100% 효율적으로 활용해 **Edge/App 2C/4G 이중화**, **PostgreSQL 16 Primary-Standby 물리 스트리밍 복제**, **관측성 격리(Observability Isolation)**를 모두 구현하는 **`Medium × 3 + Small × 2 = 8 vCPU / 16 GiB / 100 GiB`** 5-VM HA 3계층 토폴로지를 설계·실배포했다(OPA 정책 `R4 <= 5 VMs` 충족).

![Solid Cloud 5-VM HA 3계층 아키텍처 — 사용자 HTTPS 경로 vs 관리자 VPN 경로 · PG16 Primary-Standby WAL 복제 · W07 암호화 경계 및 잔여 한계 명시](diagrams/architecture-5vm.svg)

| Tier | VM 호스트명 | 오퍼링 (vCPU/RAM/Disk) | 고정 사설 IP | 외부 NAT 포트포워딩 (`10.0.1.105`) | 실행 서비스 스택 |
|---|---|---:|---|---|---|
| **Edge + App #1** | `edge-app-1` | `Medium` (`2C / 4 GiB / 20G`) | `192.168.10.10` *(VIP `.100` MASTER)* | `2201→22`, `443→443` | Nginx(TLS 1.2/1.3·L7 LB) + Keepalived(Prio 110) + FastAPI Gateway #1(:8000) + `node_exporter`(:9100) |
| **Edge + App #2** | `edge-app-2` | `Medium` (`2C / 4 GiB / 20G`) | `192.168.10.11` *(VIP `.100` BACKUP)* | `2202→22`, `8443→443` | Nginx(TLS 1.2/1.3·L7 LB) + Keepalived(Prio 100) + FastAPI Gateway #2(:8000) + `node_exporter`(:9100) |
| **Data Primary** | `data-core-1` | `Small` (`1C / 2 GiB / 20G`) | `192.168.10.20` | `2203→22` (**5432/6379 외부 차단**) | PostgreSQL 16 Primary(:5432, `wal_level=replica`, `wal_keep_size=512MB`) + Redis 7(:6379) + `postgres`/`redis`/`node` Exporters + 15분 백업 크론 |
| **Data Standby** | `data-core-2` | `Small` (`1C / 2 GiB / 20G`) | `192.168.10.21` | `2205→22` (**5432 외부 차단**) | PostgreSQL 16 Hot Standby(:5432, `pg_basebackup -Fp -Xs -R`, `modelport_repl` WAL 수신) + `postgres_exporter`(:9187) + `node_exporter`(:9100) |
| **Model + Ops** | `model-ops-1` | `Medium` (`2C / 4 GiB / 20G`) | `192.168.10.30` | `2204→22`, `3000→3000` | `mock-frontier`(:8001) + `mock-sllm`(:8002) + Prometheus(:9090, 13타깃) + Grafana AX 포털(:3000, 29패널) + `k6` + `node_exporter`(:9100) |

- **W01 요청 경로 및 `curl -w` 구간별 지연 분해 실측 (`evidence/request_timing.csv`, `2026-12-09 13:07Z`)**:
  사용자 요청 경로(`HTTPS :443` → Nginx TLS 종료 → FastAPI 5단계 검문소 → Redis/PG16/Upstream)와 관리자 VPN 경로(`SSH :2201~2205`, `Grafana :3000`)를 아키텍처 도식과 방화벽 양쪽에서 분리했다. `model-ops-1`에서 내부 VIP(`https://192.168.10.100`)로 `curl -w` 5회 반복 실측한 결과, TCP/TLS 핸드셰이크(`~8~9.5ms`)와 업스트림 추론 대기(`TTFB 381~469ms`)가 명확히 분해되었다.

| 엔드포인트 (`5회 실측`) | `namelookup` | `TCP connect` | `TLS appconnect` | `TTFB (starttransfer)` | `total` | 지연 병목 해석 (W01) |
|---|---:|---:|---:|---:|---:|---|
| `GET /healthz` | `0.03 ms` | `1.24 ~ 1.86 ms` | **`7.68 ~ 9.52 ms`** | `12.33 ~ 15.47 ms` | **`12.38 ~ 15.52 ms`** | 앱/프록시 처리 `~4~6ms`, 대부분이 TLS 핸드셰이크 구간 |
| `POST /v1/chat/completions` (`MISS`) | `0.03 ms` | `1.64 ~ 2.05 ms` | **`7.92 ~ 9.53 ms`** | **`381.14 ~ 469.12 ms`** | **`381.29 ~ 469.22 ms`** | 전체 지연의 `~97%`가 `mock-frontier(350±50ms)` 업스트림 대기 (`rt` vs `urt` 분리 진단) |

- **W02 워크로드 기반 VM 사이징 · 5-VM 실측 피크 자원 사용량 (`evidence/w02_vm_resource_peaks.log`, `2026-12-09 13:11Z`)**:
  할당된 사양(`Medium 2C/4G` vs `Small 1C/2G`)과 실제 부하 중 Prometheus 3분 최대 사용률(`max_over_time[3m]`) 및 `docker stats`를 분리 계측했다.

| VM 호스트 | 할당 사양 | 피크 CPU % (`3m`) | 피크 RAM % (`3m`) | 피크 Disk I/O % (`3m`) | 루트 디스크 점유 | 대표 컨테이너 실측 메모리 (`docker stats`) |
|---|---|---:|---:|---:|---:|---|
| `edge-app-1` | `2C / 4G` | **`30.58%`** | `17.45%` | `0.68%` | `19.71%` | `gateway 85.6MiB / 1GiB` · `nginx 4.0MiB / 128MiB` |
| `edge-app-2` | `2C / 4G` | **`20.10%`** | `21.37%` | `0.94%` | `17.41%` | `gateway 85.9MiB / 1GiB` · `nginx 3.7MiB / 128MiB` |
| `data-core-1` *(Primary)* | `1C / 2G` | **`29.36%`** | `24.17%` | **`14.82%`** | `15.85%` | `postgres 63.6MiB / 768MiB` · `redis 6.0MiB / 320MiB` |
| `data-core-2` *(Standby)* | `1C / 2G` | **`19.80%`** | `21.19%` | **`14.76%`** | `15.40%` | `postgres-standby 23.9MiB / 768MiB` *(WAL 재생 동조)* |
| `model-ops-1` | `2C / 4G` | **`12.92%`** | `20.50%` | `0.64%` | `22.17%` | `mock-frontier 48.5MiB` · `grafana 46.3MiB` · `prom 42.6MiB` |

> **W02·W04 실측 해석**: ① `data-core-1`(14.82%)과 `data-core-2`(14.76%)의 Disk I/O가 거의 동일하게 움직인 것은 PostgreSQL 16 WAL 스트리밍 복제가 실시간 디스크 재생(replay) 중임을 물리 지표로 증명한다. ② 동일 3분 창(`13:08:38Z~13:11:38Z`)의 Edge별 요청 수 합계는 `edge-app-1: 4,087.5 reqs` · `edge-app-2: 1,847.5 reqs`로 집계되었다 — 이는 3분 창이 **Baseline 후반부(`edge-app-1` 단독 ~2,240건)**와 **Improved(`edge-app-1`/`edge-app-2` 각 ~1,847건 50:50 Active-Active L7 분산)**를 함께 포함했기 때문이며, 두 Edge 모두 정상적으로 트래픽을 분산 처리함을 실증했다.

### 2.2 네트워크 격리, 5-VM `ufw` 동-서 방화벽, `network_mode: host` 및 W07 암호화 경계
Solid Cloud 2.0은 **`securitygroupsenabled = false`** 환경이므로 격리 네트워크(`192.168.10.0/24`) 내부 VM 간 동-서(East-West) 통제를 각 VM의 호스트 **`ufw`**와 **`network_mode: host`**(Docker의 `iptables` `ufw` 우회 원천 차단)로 강제한다.

- **네트워크 3요소 분리 명제 (W01 · W03)**: ① 포트포워딩(전달 대상) ≠ 방화벽(접근 허용), ② SSH 인바운드 성공 ≠ 외부 `TCP 80/443` Egress 성공, ③ 캠퍼스 NAT 주소(`10.0.1.105`)는 공용 인터넷 IP가 아닌 RFC 1918 DKU 캠퍼스/VPN 사설 NAT이며, DKU OpenVPN 대역(`10.8.0.0/24` + 게이트웨이 SNAT `10.0.0.0/24`, `0.0.0.0/0` 금지)과 `Ed25519` 키 전용 인증을 이중 적용했다.

| 대상 VM | `ufw` 인바운드 허용 규칙 (기본 정책: `deny incoming`) | 차단/격리 의도 |
|---|---|---|
| `edge-app-1/2` | `22/tcp`(VPN/SNAT/VR), `80/443/tcp`(전체), `8000/tcp`(`.10`, `.11`, `.30`만), `9100/tcp`(`.30`만), VRRP `proto 112`(피어 Edge) | 외부에서 앱 `:8000`·`/metrics` 직접 접근 차단(Nginx `:443`에서 `/metrics` `404`) |
| `data-core-1` *(Primary)* | `22/tcp`(VPN/SNAT/VR), `5432/tcp`(`.10`, `.11`, **`.21` Standby WAL**, `.30`만), `6379/tcp`(`.10`, `.11`, `.30`만), `9100/9187/9121/tcp`(`.30`만) | Edge·Standby·Ops 외 모든 경로의 DB·Redis·Exporter 접근 원천 차단 |
| `data-core-2` *(Standby)* | `22/tcp`(VPN/SNAT/VR), `5432/tcp`(`.10`, `.11`, `.20`, `.30`만), `9100/9187/tcp`(`.30`만) | 승격 후 양 Edge 쓰기 및 Ops 메트릭 외 전 포트 차단 |
| `model-ops-1` | `22/tcp`(VPN/SNAT/VR), `3000/tcp`(VPN/SNAT/VR), `8001/8002/tcp`(`.10`, `.11`만), `9090/tcp`(`192.168.10.0/24`) | Mock LLM과 Prometheus는 내부망 전용, Grafana만 VPN 경유 관리 접속 |

#### W07 전송 암호화 경계 (정직 고지 — TLS 종료 지점 vs 내부 평문 구간)
| 통신 구간 | 프로토콜 / 포트 | 암호화 상태 | 보안 보완 수단 및 상용 전환 계획 |
|---|---|:-:|---|
| **Client ↔ Nginx (`edge-app-1/2`)** | HTTPS (TLS 1.2/1.3, `:443/:8443`) | **🔒 암호화** | 자체서명 SAN 인증서, `ssl_session_tickets off` *(상용: 사내 CA/ACME + HSTS)* |
| **관리자 PC ↔ 5-VM SSH** | SSH (`:2201~2205`) | **🔒 암호화** | Ed25519 키 전용, `00-` `PermitRootLogin no`, VPN CIDR 한정 |
| **Nginx → FastAPI Gateway** | HTTP (`:8000`) | **🔓 내부 평문** | 격리망 `192.168.10.0/24` + `ufw` 피어 Edge/`.30` 한정 *(상용: loopback/mTLS)* |
| **Gateway ↔ PG16 / Redis & Primary ↔ Standby WAL** | TCP (`:5432` / `:6379`) | **🔓 비TLS** | 격리망 + `ufw` + PG `scram-sha-256`(`modelport_app`/`modelport_repl`) / Redis `requirepass` *(상용: `sslmode=verify-full` + Redis TLS)* |
| **Gateway → Mock LLM / Prometheus** | HTTP (`:8001/:8002`, `:9090`) | **🔓 내부 평문** | 격리망 + `ufw` + `/metrics` Nginx `404` 차단 *(상용: 실 외부 LLM HTTPS + mTLS)* |
| **관리자 VPN PC → Grafana** | HTTP (`:3000`) | **🔓 평문(VPN 터널 내)** | OpenVPN 터널·VR Ingress·`ufw` 제한 + 로그인 필수 *(상용: Nginx `:443` TLS 리버스 프록시 뒤 배치)* |

### 2.3 고정 5단계 검문소 요청 파이프라인 및 W05 캐시 격리 실증
![ModelPort Lite 5단계 검문소 파이프라인](diagrams/pipeline-5step.svg)

1. **1단계 — 부서 API 키 인증 (`401`)**: `X-API-Key`/`Bearer`의 SHA-256 해시를 본문 JSON 검증보다 먼저 대조.
2. **2단계 — 선행 PII 가드레일 (`422`, 캐시 선행)**: 길이 상한 선검사 후 NFKC/Zero-width/유니코드 하이픈 정규화 및 5군(주민번호·Luhn 15/16자리 카드·전화·이메일·API키) 탐지. 적발 시 원문 미저장(`audit_logs` 원문 컬럼 부재) + `422`(`error.type=pii_detected`) 반환.
3. **3단계 — 부서 격리 Redis 정확 캐시 (`HIT $0` / `BYPASS`, W05 핵심)**:
   - **Nginx 웹 캐시(`proxy_cache`)를 의도적으로 배제한 이유**: 앞단 Nginx에서 HTTP 응답을 캐싱하면 **Step 1(인증)·Step 2(PII)·부서 격리**가 모두 우회되므로, 앱 내부 Redis 데이터 캐시만 채택했다.
   - **HIT 시 생략 단계**: Step 1·2는 유지하고 **Step 4(PG `FOR UPDATE` 예산 예약)와 Step 5(LLM `350±50ms` 호출·정산)**를 완전히 생략한다.
   - **W05 5-VM 실측 (`evidence/w05_cache_miss_vs_hit.log`, `2026-12-09 13:07:23Z`, VIP `192.168.10.100`)**:

| 순서 | 호출 부서 · 프롬프트 | `X-ModelPort-Cache` | 실측 응답 시간 (`curl_time_total_s`) | 모의 과금 (`USD`) | W05 검증 의미 |
|---|---|:-:|---:|---:|---|
| **#1** | `dept=dev` · 동일 질문 1회차 | **`MISS`** | `369.25 ms` | `$0.000234` | Step 4·5 실행(업스트림 호출 및 Redis 적재) |
| **#2** | `dept=dev` · **동일 질문 2회차** | **`HIT`** | **`26.88 ms` (`13.7×` 단축)** | **`$0.000000`** | Step 4·5 생략 → 비용 `$0` 및 지연 92.7% 감소 |
| **#3** | `dept=fin` · **완전 동일 질문(타 부서)** | **`MISS`** | `360.01 ms` | `$0.000234` | **`mp:v1:{dept}:...` 멀티테넌트 부서 격리 100% 실증** |

4. **4단계 — PostgreSQL 동시성 안전 예산 예약 (`429` / DB 장애 시 Fail-Closed `503`)**: `SELECT ... FOR UPDATE` + `CHECK (spent + reserved <= limit)` + UTC 월 롤오버 + `budget_reservations` TTL 회수 + 원자적 `Idempotency-Key`(`409`/`422`).
5. **5단계 — 업스트림 호출 · 자동 폴백 · 정산 (`200` / `502`)**: `frontier` 실패 시 `sllm` 1회 자동 폴백(`fallback=true`, 캐시 미저장), 출력 `redact_pii()` 마스킹, 실제 토큰 정산 및 append-only `audit_logs` 기록.

### 2.4 고가용성(HA) · PG16 스트리밍 복제 · L7 Nginx · W11/W12 Kubernetes 개념 대응
- **Edge HA (Keepalived VRRP + Nginx L7 LB, W03 · W04)**: `edge-app-1`(Prio 110)과 `edge-app-2`(Prio 100)가 내부 VIP `192.168.10.100`을 공유하며, `chk_modelport`가 로컬 Nginx와 로컬 Gateway(`:8000/healthz`)를 모두 점검한다. `X-ModelPort-Node`는 실제 요청 처리 백엔드를 가리키며 VIP 소유자(`ip -4 addr`)와 별개다. *(CloudStack Source NAT `10.0.1.105`는 외부 `443`을 `edge-app-1`에만 정적 포워딩하므로 외부 VPN 경로는 `443`/`8443` 분리, VIP 자동 전환은 내부망 실측 — ADR-004 참조.)*
- **Data HA (PostgreSQL 16 비동기(`async`) 물리 WAL 스트리밍 복제 + `psycopg 3` 무재기동 Primary 자동 탐색)**: `data-core-1` Primary(`02-app-role.sh`로 최소권한 `modelport_repl` + `scram-sha-256` HBA 생성, `wal_level=replica`, `wal_keep_size=512MB`)에서 `data-core-2` Hot Standby(`pg_basebackup -Fp -Xs -R`, 전용 named volume `modelport_pg_standby_data`)로 비동기(`async`) WAL을 복제한다. `evidence/live_smoke_check.log`(`13:07:09Z`)에서 `pg_stat_replication` `state=streaming, sync_state=async, sent=flush=replay=0/3027AB8, replay_lag_bytes=0` 및 Standby `pg_is_in_recovery=t, status=streaming, sender_host=192.168.10.20`을 실측했다. 게이트웨이는 `PG_HOST=192.168.10.20,192.168.10.21` + **`target_session_attrs="read-write"`**(`app/gateway/store.py`)로 승격된 새 Primary를 컨테이너 재기동 없이 자동 발견한다(`REDIS_HOST=192.168.10.20`은 독립 유지).
- **Nginx L7 경로 분기표 (`config/nginx/nginx.conf`)**:

| Nginx 경로 (`:80` / `:443`) | 동작 및 속도 제한 | 설계 목적 |
|---|---|---|
| `:80 = /healthz` / `= /nginx_status` | Gateway `/healthz` 프록시 / `127.0.0.1` 전용 `stub_status` | Keepalived `vrrp_script` 생존 확인 · 로컬 연결 관측 |
| `:80 /` | `301 https://$host$request_uri` | W07 표준 HTTPS 강제 리다이렉트 |
| `:443 = /metrics` | `return 404;` | Prometheus 메트릭 외부 노출 차단 (`:8000` 내부 스크랩 전용) |
| `:443 /admin/` / `:443 /` | `mp_admin (5r/s, burst=10)` / `mp_api (100r/s, burst=200)` | 관리자 브루트포스 방어 · `/v1/*` AI 요청 및 엄격 CSP 콘솔 서빙 |

- **W11 · W12 Kubernetes 핵심 개념 대응표 *(※ 본 5-VM 프로젝트에는 K8s/Helm 미배포 — 설계 비교 및 상용 이전 매핑)***:

| 현재 5-VM / Compose 구현 | Kubernetes(W11·W12) 대응 개념 | 핵심 설계 의미 및 보안 주의점 |
|---|---|---|
| `GET /healthz` (DB/Redis 미검사) | **`livenessProbe`** | 프로세스 정지 여부만 판정 → Redis 장애로 정상 앱 연쇄 재시작 방지 |
| `GET /readyz` (PG·Redis 상태 + `backends`) | **`readinessProbe`** | 의존성 준비 여부 판정 → 콘솔 실제 백엔드 배지 및 관제 경보 연동 |
| Nginx `upstream` + Keepalived VIP `.100` | **`Service` + `Ingress`** | 단일 가상 진입점 뒤로 무상태 백엔드 분산 |
| `restart: unless-stopped` | **`restartPolicy: Always`** | 비정상 종료 시 자동 복구 |
| `config/env.example` 일반 설정 | **`ConfigMap`** | 이미지 재빌드 없이 런타임 설정 주입 |
| `.env` 비밀번호·API 키 (`chmod 600`) | **`Secret` *(⚠ 주의)*** | **K8s `Secret`의 `base64`는 인코딩일 뿐 암호화가 아니다.** 반드시 etcd 암호화·RBAC·Vault/KMS와 병행해야 한다(W12). |
| `docker-compose*.yml` `deploy.resources.limits` | **`resources.requests` / `limits`** | 컨테이너별 CPU·RAM 상한 강제 → 단일 서비스 폭주·OOM 방지 (§4.3 CPU 스로틀링 실측) |
| CI `org.opencontainers.image.revision=${{ github.sha }}` | **GitOps 불변 이미지 추적** | 실행 중 이미지가 어느 커밋에서 빌드됐는지 즉시 역추적 (`508118d` 실측) |
| 정적 Edge 2대 + `terraform` `count` 확장 | **`HPA` (수평 자동 확장)** | 상용 확장 시 CPU/RPS/`p95` 기반 Edge 파드 자동 증설 |

- **관측성 격리 (`model-ops-1`)**: Prometheus(`:9090`)가 5-VM 전체 **13개 타깃**(`edge-app-1/2` gateway·node, `data-core-1` node·postgres·redis, **`data-core-2` node·postgres**, `model-ops` node·mock-frontier·mock-sllm·prometheus — `evidence/live_smoke_check.log` **13/13 `up`**)을 15초마다 Pull하며, W13 **21개 규칙**(Fast 14.4× + Slow 6× Burn)과 Grafana **5섹션 29패널(34블록)** AX 포털을 프로비저닝한다.

---

## 3. 구축 · 재현성 (배점 12점)

### 3.1 100% Terraform CloudStack 5-VM IaC 및 W10 멀티스테이지 Docker 실측
과제 채점 기준(콘솔 수동 생성 불인정)을 100% 준수해 5-VM·네트워크·방화벽·포트포워딩·Egress·`cloud-init` 전체를 Terraform 코드로 선언했다.

```text
terraform/
├─ provider.tf             # cloudstack/cloudstack ~> 0.5.0, Terraform >= 1.5.0
├─ .terraform.lock.hcl     # windows_amd64 + linux_amd64 다중 플랫폼 잠금
├─ variables.tf            # sensitive=true, edge_offering=medium, data_offering=small (medium 선택 가능), 5개 고정 IP
├─ terraform.tfvars.example# 실제 값 제외 샘플 (terraform.tfvars는 .gitignore + .claude/settings.json 차단)
├─ data.tf                 # Zone(DKU), ^Ubuntu_24.04$ 앵커, Small/Medium, Source NAT 우회 조회
├─ network.tf              # Isolated Network(192.168.10.0/24), VPN-only Ingress, Port Forward(2201~2205), Whitelist Egress
├─ main.tf                 # 재사용 modules/vm 호출 (edge_app × 2, data_core × 2 [Primary+Standby], model_ops × 1)
├─ outputs.tf              # source_nat_ip, vip_address, 5-VM 사설 IP, SSH/HTTPS/Grafana 접속 명령 자동 출력
├─ modules/vm/             # expunge=true, root_disk_size=20GB, cloud-init user_data 주입
└─ templates/cloud-init.tftpl # Docker 설치, Keepalived(edge), keepalived_script, 00-modelport-hardening.conf sshd, 5-VM ufw
```

- **W08/W09/W10 표준 준수 및 W10 멀티스테이지 Docker 실측 (`evidence/docker_multistage_metrics.log`, `2026-12-09 13:03:19Z`)**:
  - **OpenSSH First-Match-Wins (`00-modelport-hardening.conf`)**: 사전순 최우선 파일로 `50-cloud-init.conf`보다 먼저 매칭되며, 이번 5-VM 실배포 **5/5 VM 전원**에서 `sshd -T` 실측 완료(`evidence/vm_hardening_ufw_sshd.log`).
  - **Terraform State 잠금 트레이드오프 (W09)**: 1인 개인 과제이므로 로컬 State(`terraform.tfstate`)를 `.gitignore`/`.claude/settings.json`/`package_submission.ps1`으로 보호하고, 팀/상용 환경에서는 동시 `apply` 충돌 방지를 위해 원격 백엔드(S3+Lockfile/DynamoDB 또는 `pg`) 전환이 필수임을 명시한다.
  - **W10 멀티스테이지 레이어 캐시 & 비루트 공급망 실측 (`edge-app-1` & `model-ops-1` 직접 계측)**:

| 이미지 (`docker-compose.*.yml`) | 크기 (`docker images`) | Cold `--no-cache` 빌드 | 소스만 변경 시 Cached 재빌드 | 실행 UID (`id`) | OCI 커밋 라벨 | `pip`/`setuptools` 잔존 |
|---|---:|---:|---:|---|---|:-:|
| `modelport/gateway:1.0.0` | **`413 MB`** | `87s` | **`8s` (`-90.8%` 단축)** | `uid=10001 gid=10001` | `508118d` *(실측 당시 HEAD)* | **`0` (완전 제거)** |
| `modelport/mock-llm:1.0.0` | **`244 MB`** | *(공유 1회 선빌드)* | — | `uid=10001 gid=10001` | `508118d` *(실측 당시 HEAD)* | **`0` (완전 제거)** |

> *(※ `evidence/docker_multistage_metrics.log`의 `oci_revision=508118d`는 5-VM 실환경 빌드 시점의 Git `HEAD`이며, 최종 제출 커밋의 `org.opencontainers.image.revision=${{ github.sha }}` 일치 여부는 GitHub Actions CI 3번째 잡에서 매 푸시마다 자동 검증된다.)*

### 3.2 Solid Cloud 5-VM HA 실배포 현황 (`terraform apply` 11/11 성공, `NAT 10.0.1.105`)
실제 배포 시 먼저 `-var="data_offering=medium"`(`10 vCPU / 20 GiB`)으로 쿼터 증설 적용 여부를 점검했고, Solid Cloud 계정 한도(`Account Resource Limit = 8 vCPU / 16 GiB`)가 확인되자 즉시 기본 5-VM HA 프로파일(`Medium×3 + Small×2 = 8 vCPU / 16 GiB`)로 수렴 실행(`evidence/terraform_apply.log`)해 **11개 CloudStack 리소스 전량 생성 및 5/5 VM `cloud-init: done`**을 확보했다.

| 구분 | Terraform 리소스 주소 | 실생성 결과 (Solid Cloud Zone `DKU`) | 실측 하드웨어 · 초기화 (`vm_hardening_ufw_sshd.log`) |
|---|---|---|---|
| 격리 네트워크 · NAT | `cloudstack_network.modelport` · `data.source_nat` | `mp-32227609-net` (`192.168.10.0/24`) · NAT **`10.0.1.105`** | `id=c6878585-...` |
| Edge/App #1 · #2 | `module.edge_app.cloudstack_instance.this[0..1]` | `edge-app-1/2` (`Medium`, `.10` / `.11`, SSH `2201/2202`) | `2 vCPU / 3,915 MiB` · `cloud-init: done` · `00-` SSH · `ufw active` |
| Data Primary · Standby | `module.data_core.cloudstack_instance.this[0..1]` | `data-core-1/2` (`Small`, `.20` / `.21`, SSH `2203/2205`) | `1 vCPU / 1,967 MiB` · `cloud-init: done` · `00-` SSH · `ufw active` |
| Model + Ops | `module.model_ops.cloudstack_instance.this[0]` | `model-ops-1` (`Medium`, `.30`, SSH `2204`, Grafana `3000`) | `2 vCPU / 3,915 MiB` · `cloud-init: done` · `00-` SSH · `ufw active` |
| 경계 방화벽·PF·Egress | `ingress_*` · `port_forward.*` · `egress_restricted` | VPN `10.8.0.0/24`+`10.0.0.0/24` 한정 `2201~2205`, `443/8443/3000`, Egress `80/443/53/ICMP` | `5432/6379` 외부 미개방 · TCP 25 실차단 |

### 3.3 W02 4단계 웹 진단 실측 및 AX 운영 콘솔 UI(HTTP 422 분리 · 실제 백엔드 배지) 실증
단일 명령 `./scripts/run_solidcloud_all.sh ~/.ssh/modelport_ed25519`로 5-VM 감사 → `deploy_to_vms.sh`(PG16 Primary 초기화 + `data-core-2` `pg_basebackup -Fp -Xs -R` Standby 부트스트랩 + 5-VM Compose 기동) → W01/W02/W05/W10/W12/W13/S1/S4/W14 전 단계를 자동 수행했다.

- **W02 표준 4단계 웹 장애 진단 실측 (`evidence/w02_4step_diag.log`, `2026-12-09 13:07:21Z`)**:
  1. **1단계 (프로세스)**: `edge-app-1` `gateway (healthy)`, `nginx (healthy)`, `node-exporter (Up)`, `keepalived=active`.
  2. **2단계 (리슨 소켓 `ss -tlnp`)**: `0.0.0.0:80`, `0.0.0.0:443` (`nginx`), `0.0.0.0:8000` (`uvicorn`), `*:9100` (`node_exporter`).
  3. **3단계 (VM 로컬 응답)**: `curl -skI https://127.0.0.1/healthz` → `HTTP/2 200` (`x-modelport-node: edge-app-2`, `X-Frame-Options: DENY`).
  4. **4단계 (VPN 원격 응답)**: `curl -skI https://10.0.1.105/healthz` → `HTTP/1.1 200 OK` (`x-modelport-node: edge-app-1`).

- **AX 데이터 분석 대시보드 콘솔(v8 · 당근 SEED v3 시맨틱 토큰 · Lucide 아이콘 · 7종 인라인 SVG 시각화) 및 Chrome Playwright 정량 검증**:
  - **당근 SEED Design System v3 정적 토큰(`Apache-2.0`) · Lucide 아이콘(`ISC`) · 다중 데이터 시각화 (`DESIGN.md`, `docs/DESIGN_SYSTEM.md`)**: 외부 CDN·차트 라이브러리·인라인 `style` 없이 Strict Hash CSP(`default-src 'none'`)를 100% 보존하면서, 정형화된 카드 나열 대신 비대칭 12컬럼(`8:4`, `5:7`, `5:4:3`) 관측 대시보드로 설계했다. ① **실시간 요청 지연 시계열(결과별 임펄스 막대 + 이동평균 추세선 + `500ms` SLO 임계선)**, ② **5단계 파이프라인 처리량 퍼널**, ③ **`270°` 방사형 손익분기(`5.10%`) 게이지**, ④ **비용 귀속 워터폴(`기준 원가 → -절감 차감 → =확정 지출`)**, ⑤ **컬럼 정렬(`aria-sort`) 부서 원장 테이블 + `80%` Soft-Cap 불릿 게이지 & 30셀 행 잠금 히트맵**, ⑥ **CPG `SELECT` 전용 정량 예측 팬 차트·SHAP 피처 기여도 바(`ADR-007`)**, ⑦ **`2×2` 통제 요인 실험 비교 막대 및 S4 PII 파레토 차트**를 순수 인라인 SVG로 구현했다. 실브라우저 DOM 계산 스타일 감사(`scripts/audit_seed_design.py` → `evidence/seed_design_dom_audit.json`, `1440×960`) 결과 고유 색상을 **`26/27색` → `12색`**, 글자 크기를 **`12종` → `7종`**, 모서리 반경을 **`6종 → 3~4종`**으로 유지했다.
  - **운영 인사이트 3축 단일 거버넌스 루프 (`app/gateway/ops_hub.py`, `[운영 인사이트]` 탭)**: ① **결정론적 운영 브리핑(`GET /v1/ops/briefing`)**이 공유 원장 기준 `spent_usd`와 `reserved_usd`, 만료 고아 예약금과 활성 예약, 업스트림 503 장애 플래그, PII 차단 비율(관측 분모 명시)을 분리 진단하고, ② **근거 인용형 엔지니어링 세컨드 브레인(`GET /v1/brain/entries`, `POST /admin/brain/notes`)**이 저장소 문서(`ADR-001~007` 등 11건 `public`)와 노드 로컬 메모리 뷰(`node_local_in_memory`, `admin_only`/부서별 스코프 격리·사전 PII 차단)를 분리 색인하며, ③ **실측 기반 표준 워크플로우 추천기(`GET /v1/recommendations/workflows` + 화이트리스트 `X-Workflow-ID` 9종, 합성 `SELECT` 전용 CPG 정량 뷰 스냅샷 템플릿 2종 포함)**가 `ID 태그 요청 수집 전`과 `ID 태그 요청 N건`(노드 로컬 집계)을 정직하게 구분해 5단계 가드레일을 우회하지 않고 입력창에만 안전 적용한다.
  - **HTTP 422 · 401 오류 유형 엄격 분리 및 W02 실제 백엔드 배지**: `pii_detected`에서만 Stage 2 `"422 개인정보 차단"` 및 PII 카운터 증가와 `evidence/s4_db_zero_raw_prompt.log` 합성 감사 근거를 연결하고, `idempotency_payload_mismatch`는 Stage 3 `"422 요청 키 충돌"`로 분리하며, 일반 `401`(`인증 거부 (401)`)과 로테이션 직후 구 키 `401`(`폐기 키 즉시 차단`)도 구분한다. `/readyz` `backends` 필드를 통해 클라우드(`PG 정상 · Redis 정상`)와 로컬(`SQLite 정상 · 로컬캐시 정상`)을 정확히 표기한다.
  - **Chrome Playwright 실브라우저 E2E 검증 결과**: `INLINE_STYLE_ATTRS: 0`, `CSP_ERRORS: 0`, `PAGE_ERRORS: 0`, `EXTERNAL_REQS: 0`, 라이트·다크 양쪽 탭 고유 색상 `<= 12`·글자 크기 `<= 7`·반경 `<= 4`, 필드 인라인 검증(`#prompt-error`), 워크플로우 템플릿 적용 후 `ID 태그 요청 1건` 전이 및 `pii_seq=[1건, 1건, 1건]` 전 항목 통과. *(※ Solid Cloud 5-VM은 실측 종료 후 `terraform destroy` 완료되었으므로 아래 v8 대시보드 캡처는 로컬 구동의 UI·시각화·거버넌스 검증 증빙임을 명시한다.)*

![ModelPort Lite v8 Analytics Observatory — SEED Cool Light (실시간 지연 시계열 · 270도 손익분기 게이지 · 비용 워터폴 · 부서 불릿 테이블)](../evidence/console_paper_report.png)

![ModelPort Lite v8 Analytics Observatory — SEED Dark (동일 실시간 검증 세션)](../evidence/console_graphite_live.png)

![ModelPort Lite v8 정량 예측 · 운영 인사이트 탭 (CPG 시계열 팬 차트 · 2x2 통제 실험 막대 · PII 파레토 · 운영 브리핑 · 세컨드 브레인 · 표준 템플릿)](../evidence/console_ops_insights.png)

### 3.4 W09 선언적 멱등성(`plan=0`) · 수평 확장(`2`) · 완전 재현성(`506s` 보존) 및 정리(`41s`)
W09 수업 기준에 따라 **선언적 멱등성(`No changes.`)**, **수평 확장 사전 계획(`count` 2→3)**, **전체 재구축 Cold RTO(`destroy→apply→/readyz`)**, **최종 자원 정리(`expunge=true`)**를 각각 별도 원시 로그로 입증했다.

| 버전 · 항목 | 실행 명령 | 실측 결과 | 원본 증빙 로그 |
|---|---|---|---|
| **v2 5-VM 선언적 멱등성** | `terraform plan -detailed-exitcode` | **`detailed_exitcode=0` (`No changes. Your infrastructure matches the configuration.`)** | `evidence/terraform_plan_nochange.log` |
| **v2 5-VM 수평 확장 프리뷰** | `terraform plan -detailed-exitcode` (`edge_app` 2→3, 미적용) | **`detailed_exitcode=2`** (`module.edge_app.cloudstack_instance.this[2] will be created`) | `evidence/terraform_scale_preview.log` |
| **v2 5-VM 최종 자원 정리** | `terraform destroy -auto-approve` (`expunge=true`) | **`41s` · `11 destroyed` · `REMAINING_STATE=0`** (쿼터 `0 vCPU / 0 GiB` 즉시 회수) | `evidence/terraform_destroy_5vm.log` |
| **v1 4-VM 전체 재구축 Cold RTO *(보존)*** | `destroy(38s)` → `apply(85s)` → `cloud-init(262s)` → `deploy→/readyz(159s)` | **인프라 Cold RTO `506s` (8분 26초)** *(※ v2 5-VM은 `apply`·`plan=0`·`destroy 41s`를 실측했고, 빈 상태에서의 단일 연속 Cold Rebuild 타이머는 v1 4-VM 원본을 보존함)* | `evidence/4vm_baseline_archive/terraform_repro_rto.log` |

---

## 4. 검증 · 수치 (배점 15점)

### 4.1 단위 · 동시성 · 보안 · 콘솔 422 · SEED v3 · 운영 인사이트 자동 테스트 (`pytest 80 + 실 PG16 CI 2 = 82건 PASS`)
| 테스트 스위트 | 건수 | 핵심 검증 내용 | 실행 결과 |
|---|---:|---|---|
| `tests/unit/test_pii.py` | 18 | 합성 주민번호·전화·이메일·카드·`sk-`/`AKIA`/`mp_` 키 + 전각·Zero-width 우회 12종 `422` 및 정상 6종 오탐 0건 | **18 / 18 PASS** |
| `tests/unit/test_pipeline.py` | 24 | 정상 `200`, 캐시 `HIT $0`, 타 부서 `MISS` 격리, PII 원문 미저장, 20스레드 Barrier 예산 불변식, `frontier 503` 폴백, 양쪽 장애 `502` 해제, Redis `BYPASS`, 키 교체 `401→200`, DB Fail-Closed `503`, 엄격 CSP | **24 / 24 PASS** |
| `tests/unit/test_redteam_hardening.py` | 15 | Luhn(15/16자리)+소수점 배제, 혼합구분자·유니코드 하이픈·`+82`, 출력 PII 마스킹, 원자적 `Idempotency-Key`(`409`/`422`), 월 롤오버, TTL 회수 후 지연 정산, 80% Soft-Cap, `grace_seconds`, ReDoS, `/readyz` `backends`, `console.html` HTTP 422·401 분기 회귀 검증 | **15 / 15 PASS** |
| `tests/unit/test_mock_llm.py` / `test_cache.py` / `test_store.py` | 10 | 결정적 응답·`force_503` 토글(4), 부서 키 격리·닫힌 포트 Redis Fail-Fast `<=0.25s`(3), PG Fail-Closed·원문 컬럼 부재(3) | **10 / 10 PASS** |
| `tests/unit/test_agent_and_usage.py` | 8 | `PydanticAI` HITL 읽기·`requires_approval=True` 승인/거부·`UsageLimits`, `/v1/usage/me`, OpenAI→Claude 크로스벤더 폴백, GPT-6.2-sol `OpenAIResponsesModel`, OpenAI SSE `stream=true` | **8 / 8 PASS** |
| `tests/unit/test_seed_design_and_ops_hub.py` | **5** | **SEED Doctor 정적 CSS 토큰 감사(12색·7타이포·4반경·크림색 0건·인라인 `style` 0건)**, **운영 브리핑(`spent` vs `reserved`·고아 예약·부서 격리)**, **세컨드 브레인(출처 인용·PII `422` 차단)**, **통합 HITL 회수 거버넌스 루프**, **표준 워크플로우 추천(`403` 격리·핫패스 장애 격리)** | **5 / 5 PASS** |
| `tests/integration/test_postgres_concurrency.py` | 2 | **GitHub Actions 실 `postgres:16-alpine` + `modelport_app` 최소권한**: 20스레드 `FOR UPDATE` + `DELETE audit_logs` 거부 + 월 롤오버 + TTL 지연 정산 + 원자적 멱등성 + 유예 키 교체 | **2 / 2 PASS (CI PG16)** |
| **정적·컨테이너 공급망 사전 검증** | 6종 | Blocking `trivy config` · 멀티스테이지 빌드+OCI SHA+Blocking `trivy image --ignore-unfixed` · `promtool`(21규칙, 5테스트) · `nginx -t` · `pglast` · `OPA Conftest`(5-VM 6/6 + 위반 5/5) | **전 항목 PASS** |

### 4.2 SLI / SLO / SLA 구분, 관측 기준 분리 (W06 · W13) 및 경보 구조
- **SLI · SLO · SLA 및 단기 부하 시험 판정의 엄격한 분리 (W13)**:
  1. **k6 부하 시험 HTTP 실패 기준 (`http_req_failed`)**: 관측 위치 `model-ops-1 → https://192.168.10.100/v1/chat/completions`, 분모 = 해당 시험 시간창의 총 요청 수(110s 기준 `3,107` / `3,556`건), 분자 = 비-200 HTTP 응답 또는 TCP 연결 실패.
  2. **서비스 가용성 SLI (`config/prometheus/alerts.yml`)**: 관측 위치 = Prometheus `http_requests_total{path=~"/v1/.*"}`, 분모 = `/v1/*` 전체 요청, 분자 = **`5xx`(`502`/`503`)만 오류 산정**(`422` PII 차단과 `429` 예산 차단은 정상 정책 집행이므로 오류에서 제외).
  3. **30일 가용성 SLO 목표 `99.5%` (에러버짓 `0.5%` = 월 216분) 판정**: **달성 여부 미측정 (30일 누적 운영 데이터 미확보)**. 110초 부하 시험의 `0/3,556`건 무오류로 30일 SLO 달성을 단정하지 않으며, 단기 시험 구간 오류율(`0/3,556`)과 장기 SLO 목표(`99.5%`, 미측정)를 모든 표에서 별도 표기한다.
  4. **SLA**: 외부 상용 계약 약속(본 실습 비범위; 사내 전환 시 SLO보다 완화된 `99.0%` 예시 적용).
- **W06 Prometheus Pull · `PENDING` → `FIRING` · Alertmanager 미배치 고지**:
  - `up{job="node"} == 1`(호스트 생존)과 `up{job="modelport-gateway"} == 0`(앱 장애)을 분리하고, 모든 경보는 `for:` 지속시간 동안 `PENDING`을 거쳐 `FIRING`으로 전이된다(S4 실측 `evidence/s4_alert_transitions.log` 및 CI `promtool` 단위 테스트 검증). **Alertmanager는 미배치 상태**이므로 검증 범위는 Prometheus `/alerts` `FIRING` 및 Grafana 시각화까지이며, 외부 통지(Slack/PagerDuty) 성공을 주장하지 않는다.

| SLI / SLO 지표 | 목표치 | PromQL 정의 (`config/prometheus/alerts.yml`) | 알림 등급 및 발화 조건 |
|---|---|---|---|
| **가용성 Fast Burn** | 30일 **99.5%** *(미측정)* | `modelport:sli_error_ratio:rate15m > (14.4 * 0.005)` AND `rate5m > 0.072` | **`page` (14.4×)**: `error > 7.2%`, `for: 1m` (`ModelPortAvailabilityBurnRateHigh`) |
| **가용성 Slow Burn** | 30일 **99.5%** *(미측정)* | `modelport:sli_error_ratio:rate6h > (6 * 0.005)` AND `rate30m > 0.030` | **`ticket` (6×)**: `error > 3.0%`, `for: 15m` (`ModelPortAvailabilityBurnRateSlow`) |
| **응답 지연 SLO** | **p95 <= 500ms** *(캐시 <= 100ms)* | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{path="/v1/chat/completions"}[5m])))` | `ticket`: `p95 > 0.5s`, `for: 3m` |
| **예산·가용성 보호** | 미청구 호출 0건, 노드 다운 감지 | `up{job="modelport-gateway"} == 0` / `increase(modelport_db_errors_total{stage=~"auth\|reserve"}[5m]) > 0` | `page`: `for: 1m` (`ModelPortGatewayDown`, `ModelPortDBFailClosed`) |
| **보안(S4) 경보** | PII 유출 0건, 유출 키 탐지 | `sum by (dept) (increase(modelport_pii_blocked_total[5m])) > 10` / `increase(modelport_auth_failures_total[5m]) > 20` | `page`(`ModelPortPIIBlockSpike`) / `ticket`(`ModelPortAuthFailureSpike`), `for: 1m` |

### 4.3 부하 실험 — ① 110s 합산 비교 · ② 통제 `2×2` 요인 실험 · ③ Open-Model · ④ cgroup v2 CPU 스로틀링

#### (A) 5-VM 주 단계 부하 비교 (`MODE=full`, `110s`, `10→30→60 VU`, `REPEAT_RATIO=0.35` — **두 변경 합산 효과**)
> **해석 주의 (W13 실험 통제)**: 아래 표는 `1 App·캐시 OFF` → `2 Apps·캐시 ON` **두 변경의 합산 효과**이며, 개별 기여도는 직후 **(B) `2×2` 통제 요인 실험**에서 분리한다. 또한 `0/3,556`건은 **110초 시험 구간의 HTTP 비-200 오류율**이며, 30일 가용성 SLO `99.5%` 달성 여부는 미측정이다.

| 측정 지표 (`model-ops-1 → VIP .100`) | 5-VM Baseline (`1 App · 캐시 OFF`) | 5-VM Improved (`2 Apps · Redis ON`) | 변화량 (합산 효과) | *(참고: 보존 v1 4-VM Improved)* |
|---|---:|---:|---:|---:|
| 총 처리 요청 수 (`110s` 창) | `3,107건` | **`3,556건`** | **`+14.5%`** (+449건) | *`3,594건`* |
| 초당 처리량 (`RPS`) | `28.05 req/s` | **`32.03 req/s`** | **`+14.2%`** | *`32.55 req/s`* |
| 평균 응답 지연 (`avg`) | `413.62 ms` | **`270.50 ms`** | **`-34.6%`** (`-143.12 ms`) | *`257.35 ms`* |
| 응답 지연 `p50 / p95 / p99` | `413.48 / 469.63 / 508.75 ms` | **`372.28 / 450.03 / 488.24 ms`** | `p95 -4.2%` (`< 500ms`) | *`354.2 / 423.7 / 433.2 ms`* |
| **시험 구간 HTTP 비-200 오류** *(k6)* | `0.00%` (`0 / 3,107`) | **`0.00%` (`0 / 3,556`)** | 110s 시험 오류 0건 | *`0 / 3,594`* |
| **30일 가용성 SLO 목표 `99.5%`** | **미측정** *(장기 누적 미확보)* | **미측정** *(장기 누적 미확보)* | 단기 시험과 엄격 분리 | *미측정* |
| 실제 캐시 적중률 (`Cache: HIT`) | `0.00%` (`OFF`) | **`34.39%`** | 목표 반복률 `35%` 부합 | *`33.67%`* |
| 요청당 평균 모의 비용 (`USD/req`) | `$0.000243` | **`$0.000167`** | **`-31.3%`** 즉시 절감 | *`$0.000170`* |

#### (B) W13 통제 `2×2` 요인 실험 — 앱 수평 확장(1→2대) vs Redis 캐시(OFF→ON) 기여도 분리
동일 입력·동일 `REPEAT_RATIO=0.35`·동일 `model=frontier`·동일 시간(`MODE=short 75s`, `10→30→60 VU`)·**매 실험 직전 `Redis FLUSHDB` 초기화** 조건에서 4개 조합을 전수 실측했다(`evidence/w13_factorial_2x2.log`, `evidence/k6_fac_*.json`, `2026-12-09 13:12~13:18Z`).

| 실험 조건 (`75s`, 매 실행 전 `FLUSHDB`) | 총 요청 | `RPS` | `avg (ms)` | `p95 (ms)` | `p99 (ms)` | 시험 오류 | 캐시 적중 | 모의 단가 (`USD/req`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **① `1app_off`** (`1 App · 캐시 OFF`) | `2,615` | `34.40` | `409.36` | `467.10` | `512.93` | `0/2,615` | `0.00%` | `$0.000242` |
| **② `1app_on`** (`1 App · 캐시 ON` — **캐시 단독**) | **`2,911`** | **`38.39 (+11.6%)`** | **`288.30 (-29.6%)`** | `461.99 (-5.1ms)` | `511.57` | `0/2,911` | **`32.26%`** | **`$0.000170 (-29.8%)`** |
| **③ `2app_off`** (`2 Apps · 캐시 OFF` — **서버 증설 단독**) | `2,639` | `34.96 (+1.6%)` | `401.54 (-1.9%)` | **`459.07 (-8.0ms)`** | **`501.15 (-11.8ms)`** | `0/2,639` | `0.00%` | `$0.000242 (0.0%)` |
| **④ `2app_on`** (`2 Apps · 캐시 ON` — **결합**) | **`2,926`** | **`38.70 (+12.5%)`** | **`282.84 (-30.9%)`** | **`451.94 (-15.2ms)`** | **`490.18 (-22.8ms)`** | `0/2,926` | **`31.61%`** | **`$0.000175 (-27.7%)`** |

> **인과관계 분리 결론 (W13 통제 요인 분석)**: ① **Redis 캐시**가 평균 지연 감소(`-29.6%`)와 Closed-Model 처리량 상승(`+11.6%`)의 **약 90%**, 그리고 요청당 모의 단가 절감(`-29.8%`)의 **100%**를 주도한다. ② **앱 2대 수평 확장**은 현재 60 VU 구간(Edge CPU 피크 `<= 31%`, 업스트림 I/O 대기 지배)에서 평균 지연 기여는 작지만(`-1.9%`), **꼬리 지연(`p95 -8.0~10.1ms`, `p99 -11.8~21.4ms)` 완화**와 **N+1 무중단 가용성(S1)**을 담당함을 수치로 분리 입증했다.

#### (C) W13 Open-Model 도착률 시험 (`MODE=open`, `ramping-arrival-rate 15 → 35 → 55 req/s`)
Closed-Model(`ramping-vus`)의 응답시간-처리량 결합 한계를 보완하기 위해 고정 도착률 Open-Model 시험을 수행했다(`evidence/k6_open_model.json`, `95s`). 총 **`2,812`건** 처리(`평균 29.65 req/s`, **피크 `55 req/s`**), **`dropped_iterations = 0`**, 시험 오류 **`0.00% (0/2,812)`**, `avg 278.20ms`, **`p95 453.42ms` (`< 500ms` 통과)**, `p99 475.59ms`, 캐시 적중 `33.11%`로 55 RPS 피크에서도 요청 유실 없이 안정 처리함을 실증했다.

#### (D) W12 · W13 컨테이너 CPU Limit 스로틀링 통제 실험 (`evidence/w13_cpu_throttling.log`)
W13 교안의 CPU `30m → 200m` 스로틀링 비교 원리를 Docker cgroup v2 환경에 직접 재현했다. 단일 `edge-app-1:8000` 게이트웨이에 **100% 캐시 적중(`REPEAT_RATIO=1.0`) CPU 바운드 부하(`60 VU`, `35s`)**를 가하며 `GATEWAY_CPU_LIMIT`만 `0.25` vs `1.00`으로 변경하고 커널 `cpu.stat`를 직접 계측했다.

| `GATEWAY_CPU_LIMIT` (`cpu.max`) | 총 요청 (`35s`) | `RPS` | `avg (ms)` | `p95 (ms)` | `p99 (ms)` | cgroup v2 `nr_throttled` 델타 | cgroup v2 `throttled_usec` 델타 | 지연 임계 (`p95 < 500ms`) |
|---|---:|---:|---:|---:|---:|---:|---:|:-:|
| **`0.25 CPU`** (`25000 100000`) | `1,606` | `45.87` | `1,132.95` | **`1,803.79`** | `2,000.05` | `+354 / +370 periods` (`95.7%`) | **`+49.63s`** (`+49,633,739 μs`) | **FAIL** |
| **`1.00 CPU`** (`100000 100000`) | **`7,763`** | **`221.69 (4.83×)`** | **`232.41 (-79.5%)`** | **`340.73 (-81.1%)`** | **`391.83 (-80.4%)`** | `+336 / +370 periods` | **`+8.89s` (`-82.1%`)** | **PASS** |

![5-VM HA Grafana 29패널 AX 운영 포털 실측 화면 — 13/13 수집 타깃 정상 · 번레이트 0x 평탄 · 5-VM CPU/RAM/Disk 실시간 관측](../evidence/grafana_ax_portal_overview.png)

### 4.4 W14 PostgreSQL 백업·복원 및 파괴적 Primary → Standby 무재기동 페일오버 실측

#### (1) W14 논리 백업 · 복원 · 5테이블 해시 대조 및 변조 차단 (`evidence/s1_backup_restore.log`, `2026-12-09 13:26:23~28Z`)
| 검증 항목 | 목표 / 기대 동작 | 5-VM Solid Cloud 실측 결과 |
|---|---|---|
| 백업 아티팩트 (`backup.sh`) | `.sql.gz` + `.sha256` + `.meta` (`chmod 600`) | **`modelport-20261209T132623Z.sql.gz` (`1,123,758 B`)**, `audit_logs 31,059행` 포함 5개 테이블 |
| 실측 `RPO` / 설계 크론 `RPO` | 설계 크론 `<= 15분` (`/etc/cron.d/modelport-backup`) | **카나리 실측 `3초`** (`13:26:26Z - 13:26:23Z`) *(실운영 최악 RPO는 15분 크론 주기 기준)* |
| 실측 `RTO` (DB 단독 복원) | `<= 5분` 이내 신규 DB 복원·검증 | **DB 단독 복원 `2초`** (`13:26:28Z - 13:26:26Z`) |
| 5개 테이블 행 수 & SHA-256 해시 | 5개 테이블 100% `OK` + 복원 후 조회 | **`api_keys(5)`, `audit_logs(31,059, cc796dc0f94d)`, `departments(4, 81cfb76b3bc7)`, `budget_reservations(0)`, `idempotency_records(0)` — 5/5 `OK` + Post-restore `SELECT` 검증** |
| 부정 테스트 (6바이트 변조) | `CHECKSUM MISMATCH` 출력 후 **`exit 2`** | **`tamper_exit_code=2` (PASS)** |

#### (2) PostgreSQL 16 Primary 파괴적 중단 → Standby `pg_promote()` → 무재기동 양 Edge 자동 쓰기 복구 (`evidence/pg_replication_failover.log`, `2026-12-09 13:26:29~48Z`)
| 단계 (검증 범위 엄격 분리) | 실행 및 관측 내용 | 실측 수치 / 시각 (`UTC`) |
|---|---|---|
| **① 존재·복제 확인** | `data-core-1` 카나리 5행(`pg-failover-canary-1..5`) 커밋 → `pg_stat_replication` 조회 | `192.168.10.21 \| streaming \| async \| sent=flush=replay=0/5964678 \| replay_lag_bytes=0`, Standby `t\|5` |
| **② Primary 단독 중단** | `data-core-1` `postgres` 컨테이너만 중단 (Redis 생존 분리 드릴) | `T0 = 13:26:34Z` → VIP 채팅 호출 **Fail-Closed `HTTP 503`** (미청구 호출 `0건`) |
| **③ Standby 승격** | `data-core-2`에서 `SELECT pg_promote(true, 60)` 실행 | `T1 = 13:26:38Z`, `pg_is_in_recovery=f`, **DB 승격 소요 `4초`** |
| **④ 무재기동 자동 쓰기 복귀** | **게이트웨이 재기동·`.env` 수정 0회** — `psycopg 3` (`PG_HOST=.20,.21`, `target_session_attrs=read-write`) 자동 Primary 발견 | `T2 = 13:26:46Z` 첫 `HTTP 200` (**종단 간 쓰기 RTO `12초`**) → **`edge-app-1(:443)` & `edge-app-2(:8443)` 모두 `data-core-2`에 신규 감사 행(`id=31093, 31094, 31095`) 기록** |
| **⑤ 데이터 무결성 & 한계** | 승격 후 `data-core-2` 카나리 조회 | **`5/5` 사전 카나리 무손실 (`acknowledged_writes_lost_in_trial = 0`)** *(※ 비동기 복제 특성상 네트워크 단절·디스크 급사 시 절대 RPO=0 보장은 아님)* |

---

## 5. 보안 · DevSecOps (배점 10점)

### 5.1 5계층 심층 방어 (Defense in Depth)
| 계층 | 보안 통제 메커니즘 | 구현 위치 및 5-VM 실측 |
|---|---|---|
| **1. 경계 네트워크** | Virtual Router Ingress VPN(`10.8.0.0/24`+`10.0.0.0/24`) 한정, `5432/6379` 외부 포워딩 금지, Egress `80/443/53/ICMP` 화이트리스트 | `terraform/network.tf` · TCP 25 `BLOCKED_OK` |
| **2. 호스트 & 동-서망** | **5/5 VM** `ufw` 기본 거부 + `network_mode: host` + **`00-modelport-hardening.conf`**(OpenSSH first-match-wins) 키 전용·Root 차단 | `cloud-init.tftpl` · `vm_hardening_ufw_sshd.log` (**5/5 VM 실측 완료**) |
| **3. L7 엣지(Nginx)** | TLS 1.2/1.3, `server_tokens off`, `client_max_body_size 64k`, `limit_req`(`mp_api` 100r/s, `mp_admin` 5r/s), `/metrics` `404`, 보안 헤더 | `config/nginx/nginx.conf` |
| **4. 앱·컨테이너** | SHA-256 키 인증, 캐시 선행 PII 차단(Luhn+소수점 배제)·출력 마스킹, 엄격 CSP 콘솔(인라인 `style` 0건, 422 오류 분리), 멀티스테이지 비루트 `USER 10001`, `pip/setuptools` 제거, `read_only`, `cap_drop: ALL`, 자원 상한 | `app/gateway/*` · `Dockerfile` · `docker_multistage_metrics.log` |
| **5. 데이터·감사 원장** | PG16 `scram-sha-256`, `log_statement=none`, 최소권한 **`modelport_app`**(`audit_logs` append-only), **`modelport_monitor`**(`pg_monitor`), **`modelport_repl`**(`LOGIN REPLICATION NOSUPERUSER`, `.21/32` 한정), Redis `requirepass` + `FLUSHALL`/`CONFIG` 비활성화 | `docker-compose.data*.yml` · `app/gateway/sql/02-app-role.sh` |

- **W07 SSH 키 권한 & W08 책임 공유 모델 · Shift Left**: 공개키만 `~/.ssh/authorized_keys` (`chmod 600`, `~/.ssh` `700`)에 주입하고 개인키는 로컬 PC에만 보관한다. IaaS(Solid Cloud)는 물리·하이퍼바이저를, 사용자는 게스트 OS·`sshd`·`ufw`·IaC·컨테이너·앱·DB 백업을 책임지며, 매 푸시마다 Shift-Left CI로 사용자 책임 영역의 오류를 사전 차단한다.

### 5.2 DevSecOps CI 파이프라인 (5개 잡) 및 정적 분석 개선 전후 비교
![DevSecOps CI/CD 및 AIOps 흐름](diagrams/devsecops-cicd.svg)

| CI 잡 / 보안 게이트 | 도구 및 버전 | 실행 결과 |
|---|---|---|
| **1. 시크릿 스캔** | `gitleaks/gitleaks-action@v2` (`fetch-depth: 0`) | **PASS** — 전체 Git 이력 `no leaks found` |
| **2. IaC · 설정 · 정책 · 알림** | `Terraform 1.9.8` · `TFLint v0.54.0` · Blocking `trivy config` (`v0.35.0`, `exit-code: "1"`) · `OPA Conftest v0.56.0` · `Promtool v2.55.1` | **PASS** — `fmt/validate/tflint` 0건 · HIGH/CRITICAL 0건 · OPA 5-VM 정상 6/6 + 위반 5/5 차단 · Promtool 21규칙 5/5 PASS |
| **3. 컨테이너 공급망 & 이미지 스캔** | 멀티스테이지 `docker build --build-arg GIT_SHA=${{ github.sha }}` + Blocking `trivy image` (`--ignore-unfixed`, `exit-code: "1"`) | **PASS** — OCI SHA 일치 + 수정 가능 CRITICAL/HIGH 취약점 **0건** (`CVE-2025-47273` 제거 실증) |
| **4. 단위 · 하드닝 · SEED Doctor · 운영 인사이트 · HITL** | `pytest 9.2.0` (Python 3.12, Ubuntu) | **PASS** — **80 passed, 0 failed** |
| **5. 실 PostgreSQL 16 동시성·RBAC** | `postgres:16-alpine` + `02-app-role.sh`(`modelport_app`) | **PASS** — **2 passed** (`FOR UPDATE` 20스레드 · `DELETE audit_logs` 거부 · 롤오버 · TTL 지연 정산 · 멱등성 · 유예 키 교체) |

> **`trivy image --ignore-unfixed` 적용 근거 (W08 · W10)**: 공식 `python:3.12-slim` Debian 베이스 OS 계층에는 상위 배포판 패치가 아직 발표되지 않은(`unfixed`) 커널·시스템 라이브러리 권고가 존재할 수 있어 애플리케이션 빌드 단계에서 직접 패치가 불가능하다. 대신 패치가 존재하는 모든 CRITICAL/HIGH 취약점(`setuptools` `CVE-2025-47273` 등)은 `apt-get upgrade`와 런타임 빌드 도구(`pip`/`setuptools`/`wheel`) 완전 제거로 **0건(`exit-code: 1` 차단)**을 강제하고, 미패치 OS 권고의 공격 표면은 비루트 실행(`USER 10001`), 읽기 전용 루트 파일시스템(`read_only: true`), 리눅스 권한 전면 제거(`cap_drop: ALL`)로 격리했다.

#### DevSecOps · 정적 보안 분석 개선 전후 비교표 (Shift Left 실증)
| 점검 항목 | 초기 약점 (Before) | 교정 조치 (After) | 최종 검증 |
|---|---|---|---|
| **Trivy IaC/이미지 스캔** | 비차단 `exit-code: "0"`; 최초 `trivy image`(CI `#48252534092`)에서 `setuptools 70.3.0` **`CVE-2025-47273`(HIGH)** 실차단됨 | 전량 `exit-code: "1"` 차단 + 멀티스테이지 런타임에서 `pip`/`setuptools`/`wheel`/`ensurepip` 제거 | **Before 1 HIGH → After 0 CRITICAL/HIGH (CI 5잡 GREEN)** |
| **OPA 정책 (`terraform.rego`)** | SSH만 블랙리스트 검사 → 비인가 포트·Egress 우회 가능 | `R1`(전 포트 `0.0.0.0/0` 금지)·`R2`(`{22,443,3000}` 화이트리스트)·`R3a/b`(`expunge=true`, `<=40GB`)·`R4`(`<=5 VMs`)·`R5`(Egress 화이트리스트) | 5-VM 정상 6/6 PASS · 위반 5/5 차단 |
| **호스트 SSH / UFW** | `99-modelport-hardening.conf`(first-match-wins 위험), `ufw 22/3000 Anywhere` | **`00-modelport-hardening.conf`** + `ufw` VPN/SNAT/VR CIDR 한정 | **5/5 VM 실환경 `sshd -T`/`ufw` 실측 완료** |
| **Gitleaks & 제출 ZIP** | 테스트 더미 키 오탐, ZIP 시크릿 정규식·`.log` 스캔 미비 | 더미 키 런타임 조립 + `package_submission.ps1` 실키 정규식(`.log`/`.csv`/`.svg` 포함) 및 `data-standby` 포함 | `Gitleaks 0 leaks` · `Sec Audit: PASS` |

### 5.3 시크릿 격리 및 오픈소스 라이선스 관리
- **4중 시크릿 차단**: ① `.gitignore`, ② `.claude/settings.json` `deny` 규칙, ③ GitHub Actions `Gitleaks`(`0 leaks`), ④ `scripts/package_submission.ps1`의 ZIP 압축 직전 금지 파일·시크릿 정규식 자동 감사.
- **라이선스·출처 고지**: `THIRD_PARTY.md`에 모든 Python 패키지(17종), 컨테이너 이미지(8종), IaC/보안 도구(7종), 프론트엔드 오픈소스 자산(당근 **SEED Design System v3** `@seed-design/css` `Apache-2.0` 정적 서브셋 변경 고지 · **Lucide Icons** `v0.469.0` `ISC` 인라인 SVG), 수업 참고 레포(`dku-infra-course/lab1`) 및 엔터프라이즈 MLOps–LLM 2계층 분리 공개 기술 강연 참고 출처(AWS AI x Industry Week 2025, 특정 기업 상표·로고 미사용 원칙 준수)를 명시했다.

---

## 6. AI 활용 (배점 8점)

### 6.1 멀티 AI 역할 분담(1파일 1AI 원칙)과 W14 AIOps 하네스
**사전 설계 지침서(`SPEC.md`, `CLAUDE.md`, `AGENTS.md`)**와 **권한 하네스(`.claude/settings.json`)**를 먼저 구축한 뒤 파일 소유권을 분리했으며, **개발 시점 CLI 통제**와 **런타임 AIOps 승인 게이트**를 명확히 분리했다.

1. **개발 시점 CLI 하네스 (`.claude/settings.json`)**: `deny`로 `terraform.tfvars`, `tf.plan`, `tfplan.json`, `**/*.tfstate*`, `.env`, `*.pem`, `*.key` 읽기 및 `terraform destroy`/`rm -rf`를 원천 차단하고, `ask`로 `terraform apply`/`git push`를 사람 승인에 묶으며, `allow`로 `fmt/validate/plan/pytest/trivy/conftest/gitleaks` 읽기 검증만 자동 허용한다.
2. **런타임 AIOps SRE 에이전트 (`app/gateway/agent.py`, `pydantic-ai-slim==2.79.0`)**: 읽기 전용 4종(`inspect_cluster_health`·`inspect_finops_ledger`·`inspect_security_signals`·`search_ops_second_brain`, 실제 `backends` 및 ADR/포스트모템 근거 반영)은 자율 실행하되, 상태 변경 3종(`reap_expired_reservations`, `rotate_compromised_api_key`, `recover_upstream_fault`)은 프레임워크 레벨 **`@agent.tool(requires_approval=True)`**(`DeferredToolRequests`/`DeferredToolResults`)와 **`UsageLimits(request_limit=5, tool_calls_limit=8, total_tokens_limit=6000)`**로 묶어 운영자 승인 없이는 단 한 건의 변경도 실행되지 않게 강제하며, 승인/반려 결과는 비식별 요약 레코드(`HITL-*`)로 세컨드 브레인에 자동 기록된다.

### 6.2 AI 결과물 검증 절차 및 실제 AI 오류 포착·교정 사례 (총 14건)
모든 AI 산출물은 ① 과제 안내서·W01~W14 교안 원문 대조 → ② 자동 게이트(`pytest`, Blocking `trivy`, `gitleaks`, `promtool`, `conftest`) → ③ Solid Cloud 실환경 실측 및 **독립 AI 레드팀 심사 + 실브라우저 DOM 감사**로 검증했으며, 실제로 AI가 틀렸거나 누락했던 **14건**을 포착·교정했다(`ai-log.md` 전문 수록).

| # | 단계 | AI의 잘못된 제안/코드 | 포착 방법 | 교정 조치 및 검증 |
|---|---|---|---|---|
| **1** | 기획 심사 | D-7 지연 시 *"웹 콘솔로 VM 만들고 실패 원인만 적으라"* 제안 | 안내서 PDF 3·7쪽 원문 대조 | 즉시 폐기 → W09 공식 `cloudstack ~> 0.5.0` 100% IaC 고정 |
| **2** | 교차 리뷰 | `cloud-init.tftpl` `ufw port 80/tcp` 오문법 & `keepalived_script` 누락 | `keepalived.conf.tmpl` 대조 | `port 80 proto tcp` 교정 + 시스템 계정 생성 |
| **3** | 단위 테스트 | `redis-py 8.x` 기본 재시도로 Redis 다운 시 **7.6초 지연** | 닫힌 포트 실측 테스트 | `Retry(NoBackoff(), 0)` + 5s 서킷브레이커 → **`<= 0.25s`** |
| **4** | 보안·테스트 | SQLite 동시성 플래키 단정 & 메트릭 help `gitleaks` 오탐 | 반복 `pytest` + `gitleaks` | 20스레드 Barrier 불변식 검증 + 더미 키 런타임 조립 (`0 leaks`) |
| **5** | GitHub CI | 삭제된 구버전 `trivy-action@0.28.0` 핀 지정 | `gh run watch` 실패 로그 | 공식 현행 태그 `v0.35.0` 교체 후 CI GREEN |
| **6** | 실배포 | `cloudstack_egress_firewall` `0.0.0.0/0` & VR 생성 경합(`API 530`) | Solid Cloud `apply` 실오류 | 출발지 `192.168.10.0/24` + `depends_on` 추가 |
| **7** | VPN 접속 | OpenVPN 게이트웨이 SNAT(`10.0.0.10`) 미고려 SSH 타임아웃 | `ping`·W01 25쪽·`$SSH_CLIENT` | `vpn_nat_cidr = "10.0.0.0/24"` 추가 (`0.0.0.0/0` 미개방) |
| **8** | 재현 테스트 | Egress 전 `apt` 실패 · `%{ endfor ~}` 개행 삭제 · Docker 29 병렬 빌드 충돌 | `cloud-init-output.log` 분석 | Egress 대기 루프 + `join` + 1회 선빌드 → 5/5 `done` · v1 `506s` |
| **9** | UX 콘솔 | 외부 Tailwind/폰트 CDN 및 인라인 `style`로 엄격 CSP 위반 | Chrome Playwright 감사 | 순수 CSS/SVG 전환 → 인라인 `style` 0건 · CSP 오류 0건 |
| **10** | 3-AI 레드팀 | `budget_month` 미롤오버 · 고아 예약금 · S4 `Math.random()` 카드 `140건` 오탐 · 비차단 Trivy | 3개 독립 AI 레드팀 심사 | 월 롤오버+TTL 회수+`Idempotency-Key`+Luhn+Blocking Trivy+실 PG16 CI |
| **11** | 3-AI 수업 감사 & GPT-6 | `99-` OpenSSH first-match-wins 오판 · `gpt-6.2-sol` 추론 토큰 소진/툴콜 거부 · `CVE-2025-47273` | 3벤더 교차 감사 + 실 API/CI | `00-` SSH · `reasoning_effort="low"` · `OpenAIResponsesModel` · 멀티스테이지 `pip/setuptools` 제거 |
| **12** | **5-VM 확장 & Codex 4건 교정** | ① `console.html` HTTP 422 `idempotency_payload_mismatch`를 PII 차단으로 오집계 & 로컬 백엔드 고정 표기, ② 110s 무오류를 30일 SLO PASS로 혼동·2요인 동시 변경, ③ `pg_stat_wal_receiver.received_lsn` PG16 미존재 컬럼 SQL 오류, ④ `package_submission.ps1` `data-standby.yml` 누락 | 동료 Codex 실브라우저 재현 + Claude/GPT-6 리뷰 + 5-VM 실배포 로그 | ① `console.html`/`main.py`/`agent.py` 교정 + Playwright E2E PASS, ② `2×2` 통제 실험 & 30일 SLO 미측정 분리, ③ `flushed_lsn` 교정 후 5-VM 전 항목 완주, ④ 패키저 보강 |
| **13** | **SEED v3 토큰화 & 운영 3축 GPT-6 심사** | ① v6 콘솔 `26/27색`(크림색 배경)·`12종` 반픽셀 타이포 및 라이트 경고색 `#9b7821` AA 대비(`3.9:1`) 미달, ② `search_brain` 기본 스코프·HITL `admin_only` 미분리·임의 `X-Workflow-ID` 메모리 증가 위험, ③ `mock` 모드 `fault_status()` 미갱신 및 마크다운 밑줄 삭제 | Playwright DOM 감사 + `gpt-6.2-sol` 사전/사후 심사 + `pytest`/캡처 검수 | ① SEED v3 12색(`#785806` `6.2:1` AA 전량 통과)·7타이포·4반경·바이트 해시 CSP 검증, ② `allowed_scope` 필수·`admin_only` 격리·화이트리스트 상한·`node_local_in_memory` 명시(`80/80 PASS`), ③ `fault_status()`·정규식·레이아웃 교정 |
| **14** | **수치·UI 전수 감사 & `ADR-007` 확장** | ① SVG 구 수치(`12타깃/75건/4게이트`)·미사용 `prototypes/`(`$128`) 잔존, ② `console.html` 백틱 노출 6곳 & `ops_hub.py` 불릿 파서 중복 접두사, ③ Grafana `429 No data` 정상 동작과 `0 No data` 문구 불일치 | 정적 감사 스크립트 + Chrome 시각 검수 + `pytest` | ① 전 SVG·문서 수치 통일 및 화이트 캔버스 재설계, ② `<code class="code-chip">`·Lucide 아이콘·불릿 파서 교정, ③ W06·W13 카운터 설명 정정 및 `ADR-007` 2계층 거버넌스 추가 |

---

## 7. 창의 · 상용화 · FinOps 경제성 (배점 7점)

### 7.1 5-VM HA FinOps 월간·사용자당 비용 및 손익분기 민감도 분석 (`$202/월`)
단순 성능 개선에 그치지 않고, **5-VM HA 인프라 고정비(`$202/월`)를 투자했을 때 어느 캐시 적중률부터 순절감(ROI 양전환)이 발생하는지**를 수학적 민감도 모델(`scripts/analyze_finops.py`, `docs/finops_analysis.md`)로 정량화했다.

- **가정 조건 (100% 합성 단가표)**: 임직원 5,000명(월 **1,100,000건**), 평균 1,200 tokens/req(총 `1,320M tokens/월`), Frontier `$3.00/1M`, sLLM `$0.40/1M`, **sLLM 오프로딩 15%의 분모는 캐시 적중 후 남은 캐시 미스(uncached) 토큰**.
- **5-VM HA 클라우드 고정비 `$202.00/월` 산출 근거**: `Medium(2C/4G) × 3` (`$48×3 = $144`: `edge-app-1/2` + `model-ops-1`) + `Small(1C/2G) × 2` (`$24×2 = $48`: `data-core-1` Primary + `data-core-2` Standby) + `100GB SSD` (`$10`) = **`$202/월`**. *(보존된 v1 4-VM `$128/월` 대비 월 `+$74` 증분으로 Edge 2C 확장과 PG16 Hot Standby를 추가 확보했으며, 5-VM 실측 캐시 적중률은 **`34.39%`**, 아래 모델의 `35%`는 사업 목표 가정치이다.)*

![FinOps 5-VM HA 캐시 적중률 × sLLM 오프로딩 월 총비용 민감도 및 손익분기 차트](diagrams/finops-sensitivity.svg)

| 캐시 적중률 | 기준 API 비용 (전량 Frontier) | 최적화 API 비용 (캐시 + sLLM 15%) | 5-VM HA 고정비 | 총 월 비용 | 인프라 차감 순절감 | 순절감률 | 임직원 1인당 월 비용 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| **0%** | `$3,960.00` | `$3,445.20` | `$202.00` | `$3,647.20` | `$312.80` | `7.9%` | `$0.729` |
| **20%** | `$3,960.00` | `$2,756.16` | `$202.00` | `$2,958.16` | `$1,001.84` | `25.3%` | `$0.592` |
| **35% (목표)** | **`$3,960.00`** | **`$2,239.38`** | **`$202.00`** | **`$2,441.38`** | **`$1,518.62`** | **`38.3%`** | **`$0.488`** |
| **50%** | `$3,960.00` | `$1,722.60` | `$202.00` | `$1,924.60` | `$2,035.40` | `51.4%` | `$0.385` |

- **손익분기 해석**: sLLM 오프로딩이 전혀 없는(0%) 보수적 조건에서도 캐시 적중률이 **`5.10%`(= `$202 / $3,960`)만 넘으면** 5-VM HA 인프라 고정비를 완전히 회수한다. 목표 반복률 35%(실측 `34.39%`) 달성 시 연간 **`$18,223`** 규모의 순절감과 동시에 PII 0건 유출·예산 초과 0건·Edge/DB HA 거버넌스를 함께 확보한다.

### 7.2 10배 상용 확장 로드맵 (5,000명 → 50,000명 · 월 1,100만 건) 및 잔여 한계 해소
| 예상 병목 / 잔여 한계 | 현재 5-VM HA 구조의 한계 | 10배 확장(5만 명) 상용 해법 | 기대 효과 |
|---|---|---|---|
| **1. PG16 비동기 복제·수동 승격 & 행 잠금** | `async` WAL 복제 + 수동 `pg_promote()` + 부서 행 `FOR UPDATE` 직렬화 | **Patroni + etcd 자동 승격 HA** + **하이브리드 원장(Redis Cluster 버킷 + PG 배치 정산)** | 무인 DB 페일오버 `RTO <= 30s`, 쓰기 10배 확장 |
| **2. Redis 7 단일 노드 포화** | `data-core-1` 단일 인스턴스(`256MB`, 장애 시 `BYPASS`) | **Redis Sentinel / Cluster (3샤드)** + 부서별 LRU 쿼터 분리 | 캐시 가용성 99.95%, 대용량 워킹셋 유지 |
| **3. Keepalived 선점형 VRRP & 정적 2 Edge** | L3 VIP 전환 시 in-flight TCP reset(`2.65%`) · 외부 `443` 단일 PF | 단기: Keepalived **`nopreempt`** / 상용: **매니지드 ALB/NLB + K8s HPA** | 무중단 롤링 배포, 피크 자동 탄력 확장 |
| **4. 정규식 PII 경계 & `model-ops-1` 단일** | 구조화 PII 중심 · Alertmanager 미배치 · 단일 Ops 호스트 | **Stage 2.5 한국어 NER/DLP(Presidio/KoNER)** + **Alertmanager(Slack/PagerDuty) + 관측 이중화** | 문맥 기밀 커버리지 확대 + E2E 알림 자동화 |
| **5. 자체서명 TLS & 내부 평문 구간** | 내부 `:8000/:5432/:6379` 비TLS · 정적 `.env` | **사내 CA/ACME + HSTS**, **PG `sslmode=verify-full` + mTLS**, **Vault/KMS 동적 시크릿** | ISMS-P / ISO 27001 감사 요건 충족 |

### 7.3 산업 도메인 확장 레퍼런스 — 정량 예측(Custom ML · Read-Only 뷰)과 생성형 LLM 리포팅(AI Gateway) 2계층 거버넌스 (`ADR-007`)
제조·식품·유통(CPG) 기업의 원자재 시황 예측·구매 의사결정이나 재무 손익 분석처럼 **수치 정확도가 생명인 업무**를 단일 프롬프트 LLM 호출로 처리하면 환각(Hallucination) 수치 생성과 ERP 원천 단가·거래처 기밀 유출이 동시에 발생한다. 이를 방지하기 위해 AWS AI x Industry Week 2025 공개 CPG MLOps–LLM 아키텍처 패턴을 W01~W14 수업 원리로 재해석해 **결정론적 정량 예측 계층(Tier 1)**과 **통제형 LLM 의사결정 리포팅 계층(Tier 2, `ModelPort Lite`)**을 엄격히 분리했다(`docs/ADR.md` `ADR-007`, `app/gateway/ops_hub.py` 합성 CPG 표준 템플릿 2종).

![정량 예측(Custom ML) 읽기 전용 뷰와 전사 AI 어시스턴트 거버넌스 2계층 레퍼런스 구조도](diagrams/cpg-mlops-llm-governance.svg)

| 수업 원리 | Tier 1: 정량 예측 · 데이터 계층 *(레퍼런스 / `SELECT` 전용 뷰)* | Tier 2: 생성형 LLM 리포팅 거버넌스 *(5-VM 실측 `ModelPort Lite`)* | 분리 설계 효과 |
|---|---|---|---|
| **W01 · W07 망분리 & 최소권한** | 사내 VPN·단일 엔드포인트 뒤에서 ERP·기상·환율 정제 후 예측값·오차율(`MAPE`)·피처 기여도만 **`SELECT` 전용 뷰**로 노출 (원천 DB 쓰기·DDL 권한 0) | 외부 LLM으로 나가기 전 **Step 1 인증 → Step 2 PII·기밀 정규식 `422` 차단(원문 미저장)** 강제 | LLM 프롬프트 주입이나 오작동이 사내 기간계 원천 DB로 전이되는 경로를 물리·권한 양면에서 차단 |
| **W05 · W13 정량 지표 고정 & 부서 캐시** | 최근월물·원월물 예측치와 3개월 누적 `MAPE`, 피처 가중치 변동을 결정론적 배치 파이프라인이 산출 | 아침 시황·판촉 회의 전 동일 정량 스냅샷 요약 질의를 `mp:v1:{dept}:{model}:{ver}:{sha256}`(TTL 600s)로 캐싱 (`HIT $0`, `26.9ms`) | LLM의 임의 산술 계산(환각)을 금지하고 부서 내 반복 브리핑 비용·지연을 동시 절감 |
| **W04 · W14 복합 장애 내성 & HITL** | 정량 배치 지연·결측 시 이전 검증 스냅샷 유지 | 주력 `frontier` 장애 시 경량 `sllm` 1회 자동 폴백, 예산 폭주 시 `FOR UPDATE` `429` 방어, 운영 변경은 `PydanticAI` `requires_approval=True` 승인 후 실행 | 외부 LLM 장애나 부서 예산 소진이 정량 데이터 파이프라인이나 타 부서 업무로 번지지 않음 |

> *(※ 범위 구분 고지: 본 과제에서 Solid Cloud 5-VM 실측으로 구축·검증한 범위는 우측 Tier 2 **`ModelPort Lite` AI 게이트웨이 및 공유 원장 인프라**이며, 좌측 Tier 1 시계열 ML 학습 파이프라인은 외부 상용 데이터 라이선스·상표 비사용 원칙[과제 안내서 6쪽]에 따라 100% 합성 `SELECT` 전용 정량 스냅샷 템플릿[`mkt-cpg-cost-margin-brief-v1`, `fin-cpg-commodity-hedge-v1`]과 레퍼런스 아키텍처로 연결했다.)*

---

## 8. 시나리오 대응 — S1(동시 복합 장애 + PG16 페일오버) + S4(클린 보안 사고) (배점 20점)

필수 요건(S1 또는 S4 포함 2개 이상)을 상회해 **S1(Before 단일 Edge 중단 vs After 동시 20-VU 복합 장애 + Redis BYPASS + PG16 Primary→Standby 무재기동 페일오버)**과 **S4(5-VM 클린 보안 재실측 + `inactive→pending→firing` 전이 + Egress 차단)** 두 시나리오를 모두 W14 표준 **7섹션 + `5 Whys` 근본 원인 분석 + 원인 3분류 + `Terraform HCL diff` 재발 방지 코드** 규격으로 실측·작성했다(`scenarios/S1_failover_postmortem.md`, `scenarios/S4_security_postmortem.md`).

### 8.1 시나리오 S1 — Before(`20s` 전면 중단) vs After 동시 2중 장애(Edge+업스트림) + 분리 드릴(Redis · PG16 페일오버)
- **실측 개요 (`2026-12-09 13:21:14 ~ 13:26:48 UTC`, ※ 외부 NAT `:443/:8443`은 정적 포워딩 제약이 있어 VIP 전환은 내부망 `192.168.10.100` 기준 실측, 동시 장애는 Edge+업스트림 2종이며 Redis·PG16은 독립 분리 드릴)**:
  1. **S1a 개선 전 대조군 (`evidence/s1_before_single_edge.log`)**: 단일 Edge 직접 경로(`https://192.168.10.10/healthz`)에서 `edge-app-1` 전체 중단 → `13:21:20Z~39Z` **19/28회 연속 `HTTP 000` (`20초` 전면 중단)**.
  2. **S1b 개선 후 동시 2중 장애 (`evidence/s1_curl_probe.log`, `s1_simultaneous_drill.log`, `s1_simultaneous_k6.json`)**: `20 VU` 실시간 채팅 부하(`905`건)가 흐르는 **동시에** `edge-app-1` 전체 스택 중단 + `mock-frontier force_503=true` 주입.
     - 내부 VIP `/healthz` 1초 프로브: **`55/55 HTTP 200` (실패 0건)**, `ip -4 addr` VIP 소유권 `edge-app-1 → edge-app-2 → edge-app-1` 전환 확인.
     - 동시 20-VU 실시간 채팅: **`881/905 (97.35%) HTTP 200`**, **HTTP `5xx` 0건 · HTTP `429` 0건** *(전체 비-200 실패율 `2.65%` = `24`건은 `13:22:15Z` VRRP 전환 및 `13:22:58~59Z` 선점형 Failback 순간의 진행 중 HTTP/2 TCP 소켓 reset/timeout — 이로 인해 k6 `http_req_failed`/`checks` 임계값은 **`FAIL`** 판정되었으며 Keepalived `nopreempt` 튜닝 교훈을 도출)*, **`396`건 `frontier→sllm` 자동 폴백**, **성공 응답(`expected_response:true`) `p95 = 434.03ms` (`PASS` < 500ms)** / 전체 요청(TCP reset 포함) `p95 = 438.55ms`.
  3. **S1c Redis 분리 드릴 & S1d PG16 비동기 Primary→Standby 분리 드릴**: Redis 중단 시 **`HTTP/2 200` (`Cache: BYPASS`)**; PG16 Primary 단독 중단 시 **Fail-Closed `HTTP 503`** → `data-core-2` `pg_promote(true, 60)` **`4초`** → **게이트웨이 무재기동·`.env` 무수정 자동 쓰기 복구 `12초`**(`edge-app-1`/`edge-app-2` 모두 `id=31093~31095` 기록, **`5/5` 사전 카나리 무손실**).

| S1 개선 전후 비교 | 개선 전 (단일 Edge · 단일 DB · 폴백 없음) | 개선 후 (5-VM HA 실측) | 검증 근거 |
|---|---:|---:|---|
| Edge 중단 시 `/healthz` 가용성 | **`19/28 HTTP 000` (`20초` 전면 중단)** | **`55/55 HTTP 200` (실패 0건)** | `s1_before_single_edge.log` vs `s1_curl_probe.log` |
| 동시 20-VU 채팅 + Edge 중단 + `frontier 503` | *미실측 (단일 Edge `/healthz` 20s 전면 `HTTP 000` 실측 기반 설계 대조; 폴백 미구현 시 `502`)* | **`881/905 (97.35%) HTTP 200`**, **`0 5xx`**, **`396`건 `sllm` 폴백**, 성공 `p95 434.03ms` (전체 `438.55ms`, k6 `failed/checks FAIL`) | `s1_simultaneous_drill.log` · `s1_simultaneous_k6.json` |
| Redis 중단 시 응답 · 지연 | 로컬 기본 재시도 **`~7.6s`** | **`HTTP/2 200` (`Cache: BYPASS`)**, 로컬 Fail-Fast `<= 0.25s` | `s1_simultaneous_drill.log` · `test_cache.py` |
| PG16 Primary 중단 시 보호 & 복구 | `pg_dump` 복원까지 쓰기 중단 | **Fail-Closed `503` (미청구 0건)** → `pg_promote` **`4s`** → **무재기동 쓰기 RTO `12s`** (`5/5` 카나리) | `evidence/pg_replication_failover.log` |
| W14 백업·복원 무결성 | 수동 복원 | `31,059`행 **`RPO 3s / RTO 2s`** · 5/5 테이블 SHA-256 `OK` · 변조 **`exit 2`** | `evidence/s1_backup_restore.log` |

![5-VM HA Grafana AX 포털 — S1 장애 내성(frontier 503 폴백 · Redis BYPASS · 5-VM CPU/RAM/Disk I/O 실시간 관측)](../evidence/grafana_ax_portal_infra.png)

### 8.2 시나리오 S4 — 5-VM 클린 보안 재실측 (`1,821/1,821` 체크 100% · 카드 오탐 0건 · `pending → firing` 실측)
- **실측 개요 (`2026-12-09 13:23:35 ~ 13:25:52 UTC`)**: Luhn + `(?<![\d.])` 소수점 배제 및 영숫자 페이로드 교정을 완료한 `s4_attack.js` (`DURATION=85s`, `ROTATE_AT=20s`, 총 `1,677` 요청)를 5-VM 실환경에서 재실행하고 Prometheus `/api/v1/alerts`를 3초 주기로 폴링했다.
  - **k6 전 항목 100.00% 통과**: **`1,821 / 1,821` checks PASS (`0 failed`)** — `s4_pii_blocked=330`, `s4_pii_not_blocked=0`, `s4_leaked_key_ok_before_rotation=145`, **`s4_revoked_key_rejected=990`**, **`s4_revoked_key_accepted=0`**, `s4_guess_accepted=0`.
  - **1차 4-VM 카드 오탐(`140건`) 완전 제거 & `330` vs DB `78` 집계 대조**: `s4_pii_blocked=330`은 로테이션 전(`[0s,20s]`) Step 2 PII **`HTTP 422` 차단 `78건`**(`audit_logs` 분포: **`api_key 24 · rrn 14 · phone 14 · email 14 · card 12`** — 소수점 오탐 **0건**)과, 로테이션 직후(`[20s,85s]`) Step 1 폐기 키 **`HTTP 401` 선차단 `252건`**의 합계이다(`78 + 252 = 330`). 원문 미저장은 `audit_logs` 원문 컬럼 부재 + `log_statement=none` + Redis 전체 키 및 **전체 값(`xargs -n1 redis-cli GET | grep -cE`) 전수 스캔 결과 `0건`**으로 입증했다(`evidence/s4_db_zero_raw_prompt.log`).
  - **W06 경보 상태 전이 실측 (`evidence/s4_alert_transitions.log`)**: `13:23:35Z inactive` → `13:23:53Z pending (activeAt=13:23:51.588Z)` → `13:24:53Z firing`으로 `ModelPortPIIBlockSpike (page, mkt)`와 `ModelPortAuthFailureSpike (ticket)` 양쪽 모두 `for: 1m` 전이를 정확히 실증했다. *(※ 예약 로테이션 실행이며 Alertmanager 외부 통지는 미배치 범위 명시.)*

| S4 보안 통제 항목 | 개선 전 (기본 / v1 1차 오탐) | 개선 후 (5-VM 클린 실측 + CI 5잡) | 검증 근거 |
|---|---|---|---|
| 합성 PII 차단 & 오탐 제거 | 기본 `0%` / v1 `card 140건` 오탐 | **`s4_pii_blocked=330`, `200` 통과 `0건`, 카드 오탐 `0건`(`card 12건`), DB/Redis 원문 `0건`** | `s4_attack_output.log` · `s4_db_zero_raw_prompt.log` |
| 예약 로테이션 후 유출 키 차단 | 수동 교체·재기동 | **`/rotate` `< 1초` 내 구 키 `990/990` 전량 `401` (`s4_revoked_key_accepted=0`)** | `evidence/s4_attack_output.log` |
| W06 경보 `PENDING → FIRING` | 탐지 불가 | **`13:23:35Z inactive → 13:23:53Z pending → 13:24:53Z firing`** 실측 | `evidence/s4_alert_transitions.log` |
| 5/5 VM SSH/UFW · Egress · OPA | `99-` SSH · `protocol=all` | **5/5 VM `00-` SSH + VPN `ufw` 실측**, **TCP 25 `BLOCKED_OK`**, **OPA `R1~R5` 5/5 차단** | `vm_hardening_ufw_sshd.log` · `s4_db_zero_raw_prompt.log` |
| 감사 원장 위변조 방지 | 일반 계정(`DELETE` 가능) | **`modelport_app` append-only (`INSERT/SELECT` 전용 — 실 PG16 CI `DELETE` 거부 실증)** | `sql/02-app-role.sh` · PG16 CI |

![5-VM HA Grafana AX 포털 — FinOps 부서별 예산·캐시 적중 및 S4 보안 가드레일(PII 5종 차단 · 401 급증) 실측 캡처](../evidence/grafana_ax_portal_security.png)

> *(※ W06·W13 메트릭 해석: 위 화면의 `예산 차단 429 (부서별)` 패널에 표시된 `No data`는 스크랩 오류가 아니라, 해당 관측 시간창에서 예산 한도 초과(`HTTP 429`)가 `0건`이어서 부서 라벨이 붙은 Prometheus 카운터 시계열이 아직 초기화·방출되지 않은 정상 동작이다.)*

---

## 부록 — W01~W15 수업 핵심 매핑, 제출물 구성 및 재현 명령어

### A.0 W01 ~ W15 전체 주차 수업 핵심 개념 ↔ ModelPort Lite 5-VM 실측 매핑표
| 주차 | 강의 핵심 주제 | ModelPort Lite 반영 내용 | 5-VM 실측 / 코드 증빙 |
|---|---|---|---|
| **W01** | 다중 서버 분할 트레이드오프, 서비스 경로 분리, `curl -w` 지연 분해, VPN/Egress | 사용자 HTTPS vs 관리 VPN 경로 분리 도식, `curl -w` TLS(`8~9.5ms`) vs TTFB(`381~469ms`) 분해 | `diagrams/architecture-5vm.svg`, `evidence/request_timing.csv` |
| **W02** | 할당 사양 vs 실자원 사용량, 4단계 웹 진단, 백엔드 정확 표기 | 5-VM CPU/RAM/Disk 피크 + `docker stats`, 4단계 진단 실측, `/readyz` `backends` 정확 배지 | `evidence/w02_4step_diag.log`, `w02_vm_resource_peaks.log`, `console.html` |
| **W03** | SPOF 제거, Keepalived VRRP VIP Failover, VIP 소유 vs 백엔드 구분 | Before 단일 Edge `20s` `HTTP 000` vs After VIP `55/55 HTTP 200` + `ip -4 addr` 전환 + `nopreempt` 교훈 | `s1_before_single_edge.log`, `s1_curl_probe.log`, `s1_simultaneous_drill.log` |
| **W04** | Nginx L7 리버스 프록시, 요청 분배, Stateless 앱 vs 공유 Data HA | L7 경로 분기표(`/metrics 404`, `/admin/ 5r/s`), Edge Active-Active 분산 집계, PG16 Standby 이중화 | `config/nginx/nginx.conf`, `w02_vm_resource_peaks.log` |
| **W05** | 웹 캐시 vs 데이터 캐시, MISS→HIT 짝 비교, 멀티테넌트 격리 | Nginx 웹캐시 의도적 배제, `dev MISS 369ms → HIT 26.9ms($0) → fin MISS` + `2×2` 캐시 단독 분리 | `evidence/w05_cache_miss_vs_hit.log`, `w13_factorial_2x2.log` |
| **W06** | Prometheus Pull·`up`, `PENDING→FIRING`, Alertmanager 분리 고지 | 13/13 타깃 `up`, `inactive→pending→firing` 실측 타임스탬프, Grafana 29패널(0건 구간 `429` 라벨 미방출 원리 확인), Alertmanager 미배치 고지 | `live_smoke_check.log`, `s4_alert_transitions.log`, `grafana_*.png` |
| **W07** | 접근 경계·최소 권한, TLS 종료 전후 암호화 범위, 원문 미저장 증빙 | 5/5 VM `ufw` + `00-` SSH, TLS vs 내부 평문 표, `modelport_app`/`monitor`/`repl`, HTTP 422 분리 + `s4_db_zero_raw_prompt.log` | `vm_hardening_ufw_sshd.log`, `sql/02-app-role.sh`, `s4_db_zero_raw_prompt.log` |
| **W08** | IaaS 책임 공유, Shift Left, OpenSSH first-match-wins, 포트폴리오 구조 | `00-modelport-hardening.conf`, 5잡 Shift-Left CI, `README` 구성도→ADR→실측 연결, 5-VM `$202/월` FinOps 차트 | `cloud-init.tftpl`, `README.md`, `diagrams/finops-sensitivity.svg` |
| **W09** | Terraform 선언적 IaC, `count` 확장, `plan=0` 멱등성, `expunge=true`, State | 11/11 실생성, `plan -detailed-exitcode 0`, `edge_app 2→3` `exit 2`, `destroy 41s (0 state)`, v1 `506s` Cold RTO 보존 | `terraform_plan_nochange.log`, `terraform_scale_preview.log`, `terraform_destroy_5vm.log` |
| **W10** | 멀티스테이지 빌드, 레이어 캐시, 비루트 UID, 불변 커밋 태그, 볼륨 보존 | `cold 87s → cached 8s (-90.8%)`, `413MB`, `uid=10001`, `oci_revision=508118d`, `pip/setuptools=0`, Blocking `trivy image` | `evidence/docker_multistage_metrics.log`, `.github/workflows/ci.yml` |
| **W11·W12** | 프로브 구분, `ConfigMap`/`Secret`(base64≠암호화), 자원 상한·CPU 스로틀링, K8s 비교 | `/healthz` vs `/readyz`, 5 Compose 자원 상한, **cgroup v2 `0.25 vs 1.00 CPU` `4.83× RPS` 실측**, K8s 미배포 개념 대응표 | `evidence/w13_cpu_throttling.log`, `docker-compose*.yml`, `REPORT.md` §2.4 |
| **W13** | SLI/SLO/SLA, 30일 SLO 분리, Fast+Slow Burn, 통제 부하 실험(Closed/Open) | 110s `0/3,556` vs 30일 `99.5%` 미측정 분리, **`2×2` 통제 실험**, **Open-Model `dropped=0`**, Fast `14.4×`/Slow `6×` | `w13_factorial_2x2.log`, `k6_open_model.json`, `config/prometheus/alerts.yml` |
| **W14** | RPO/RTO 정량 검증, 백업 무결성(`exit 2`), DB 페일오버, AIOps 승인 분리, 7섹션 포스트모템 | `31,059`행 `RPO 3s / RTO 2s`·변조 `exit 2`, **PG16 `4s` 승격·`12s` 무재기동 쓰기 RTO(`5/5` 카나리)**, `.claude/settings.json` + `PydanticAI` HITL, S1·S4 포스트모템 | `s1_backup_restore.log`, `pg_replication_failover.log`, `agent.py`, `scenarios/S1·S4` |
| **W15** | 주차 게시 자료 확인 | 12월 7일 LMS 확인 기준 추가 강의 영상·첨부 자료 없음 확인 완료 | 수업 인계 문서 확인 완료 |

### A.1 Public GitHub 저장소 및 제출물 구조
- **Public GitHub URL**: `https://github.com/Suya020504/modelport-lite` (`main` 브랜치, Gitleaks 0 leaks, CI 5/5 GREEN)
- **제출 아카이브 구조** (`scripts/package_submission.ps1`로 금지 파일·시크릿 정규식 0건 자동 감사 후 패키징):
  - `REPORT.md`, `REPORT.pdf` (1:1 동일 내용), `README.md`, `DESIGN.md`, `SPEC.md`, `CLAUDE.md`, `AGENTS.md`, `ai-log.md`, `THIRD_PARTY.md`, `docs/ADR.md`, `docs/INTERVIEW_FAQ.md`
  - `.claude/settings.json`, `.github/workflows/ci.yml`, `terraform/` (`tfvars`/`tfstate` 제외), `policy/`, `app/`, `config/`, `docker-compose*.yml` (`data-standby.yml` 포함), `scripts/`, `tests/`, `docs/`, `scenarios/`, `evidence/` (5-VM·SEED 감사 실측 43종 + `4vm_baseline_archive/` 12종)

### A.2 제3자(조교/평가자) 재현 실행 순서
```bash
# 1. 로컬 단위·동시성·보안·SEED Doctor·운영 인사이트 3축·PydanticAI HITL 테스트 (80 passed; CI 실 PG16 2 passed = 82건)
pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python -m pytest -v
python scripts/audit_seed_design.py

# 2. FinOps 5-VM HA($202/월) 민감도 분석 및 SVG 차트 재실행
python scripts/analyze_finops.py --baseline evidence/k6_baseline.json --improved evidence/k6_improved.json --out docs/finops_analysis.md --svg docs/diagrams/finops-sensitivity.svg

# 3. Solid Cloud 5-VM HA Terraform 배포 (DKU OpenVPN 연결 및 terraform.tfvars 준비 후)
cd terraform
terraform init
terraform fmt -check -recursive && terraform validate
terraform plan -out=tf.plan
terraform show -json tf.plan > tfplan.json
conftest test tfplan.json -p ../policy/
terraform apply tf.plan

# 4. 5-VM 배포 · PG16 스트리밍 복제 · k6(합산/Open/CPU/2x2) · S1(Before/After 동시) · S4(클린) · 백업/복원 · PG16 페일오버 실측
cd ..
./scripts/run_solidcloud_all.sh ~/.ssh/modelport_ed25519
./scripts/run_solidcloud_factorial.sh ~/.ssh/modelport_ed25519

# 5. 보고서 PDF 재생성 및 제출 ZIP 패키징 (보안 감사 자동 실행)
python scripts/build_report_pdf.py
powershell -ExecutionPolicy Bypass -File scripts/package_submission.ps1
```

### A.3 참고 자료 및 오픈소스 출처
- 단국대학교 2026-2 「인프라 설계 및 구축」 과제 안내서 및 W01~W14 공식 실습 교안·강의 전사본
- Solid Cloud CloudStack Provider 참조 패턴: `https://github.com/dku-infra-course/lab1`
- 전체 사용 패키지·컨테이너 이미지·도구 버전 및 라이선스 상세 목록: `THIRD_PARTY.md`
