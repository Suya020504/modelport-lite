# ModelPort Lite

**부서별 AI 비용과 개인정보를 관리하는 사내 게이트웨이** · 단국대학교 「인프라 설계 및 구축」 개인 프로젝트

구매팀의 아침 회의에서 여러 사람이 같은 시황 보고서를 요약하면 그때마다 AI 비용이 듭니다. 다른 부서까지 답변을 공유하면 내부 정보가 섞일 수 있습니다. ModelPort Lite는 부서와 모델이 같은 요청에 한해 답변을 재사용하고, 민감한 정보가 포함된 질문을 먼저 걸러냅니다.

공개 저장소 [github.com/Suya020504/modelport-lite](https://github.com/Suya020504/modelport-lite)

[55초 시연 영상](docs/demo.mp4) · [직접 실행](#8-로컬-시연-방법-및-문서-안내) · [보고서 PDF](docs/REPORT.pdf) · [수업 적용표](#4-주차별-수업-적용) · [자동 검사](https://github.com/Suya020504/modelport-lite/actions)

![같은 부서의 첫 질문과 반복 질문의 비용과 응답 시간을 비교하는 로컬 화면](evidence/console_paper_report.png)

### 설계하면서 확인한 두 가지 질문

**비용을 줄이면서 부서별 답변을 분리할 수 있을까?**

Solid Cloud에 가상머신 5대를 배치했습니다. 같은 부서가 같은 질문을 다시 보냈을 때 응답 시간은 369.25ms에서 26.88ms로 줄었고 두 번째 요청의 모의 비용은 0이었습니다. 다른 부서의 같은 질문은 별도로 처리했습니다. [캐시 확인 기록](evidence/w05_cache_miss_vs_hit.log)

**서버가 정상이면 직원도 답변을 받았을까?**

내부 상태 점검은 55회 모두 성공했습니다. 하지만 서버 한 대와 주력 모델이 동시에 멈췄을 때 채팅 905건 중 24건은 실패했습니다. 그래서 상태 점검과 채팅 성공률을 따로 기록하고, 대시보드에서도 연결 상태와 요청 결과를 구분했습니다. [장애 대응 기록](scenarios/S1_failover_postmortem.md)

기획부터 5대 구성의 배포와 실험, 화면 구현까지 개인 과제로 진행했습니다. AI 도구를 사용한 과정과 검증 중 발견한 오류는 [AI 활용 기록](ai-log.md)에 정리했습니다.

> **안내 사항**
> - 부서, 질문, 단가와 원자재 수치는 합성 예시입니다. 영상의 대시보드와 아래 캡처는 별도 로컬 실행에서 가져왔습니다. 43초부터 나오는 그래프는 12월 9일 Solid Cloud 시험 기록입니다.
> - 실습에 사용한 사설망 주소는 내부 경로를 설명하기 위해 남겼습니다. [종료 로그](evidence/terraform_destroy_5vm.log)에는 관리 자원 11개를 삭제한 기록이 있습니다. [이전 4대 실험](evidence/4vm_baseline_archive/)은 분리했습니다.

---

## 목차
1. [왜 이 구조로 설계했나 (정량 예측 뷰와 LLM 게이트웨이 분리)](#1-왜-이-구조로-설계했나-정량-예측-뷰와-llm-게이트웨이-분리)
2. [전체 인프라 아키텍처와 5단계 요청 파이프라인](#2-전체-인프라-아키텍처와-5단계-요청-파이프라인)
3. [AI 요청과 운영 분석](#3-ai-요청과-운영-분석)
4. [주차별 수업 적용](#4-주차별-수업-적용)
5. [Solid Cloud 5-VM 실측 결과 요약](#5-solid-cloud-5-vm-실측-결과-요약)
6. [구축하면서 겪은 시행착오와 해결 기록](#6-구축하면서-겪은-시행착오와-해결-기록)
7. [남은 한계와 상용 환경 전환 시 보완 과제](#7-남은-한계와-상용-환경-전환-시-보완-과제)
8. [로컬 시연 방법 및 문서 안내](#8-로컬-시연-방법-및-문서-안내)

---

## 1. 왜 이 구조로 설계했나 (정량 예측 뷰와 LLM 게이트웨이 분리)

구매팀이 원재료 가격 변동을 요약하는 사례를 가정했습니다. 원가와 오차율은 사전에 계산한 합성 예시로 제공하고, AI는 그 수치를 활용해 보고서를 작성하는 역할을 맡습니다. 이 과제에서 실제로 구축하고 시험한 부분은 질문을 검사하고 비용을 관리하는 게이트웨이입니다. [설계 근거](docs/ADR.md)

![정량 예측(Custom ML) 읽기 전용 뷰와 전사 AI 어시스턴트 거버넌스 2계층 구조](docs/diagrams/cpg-mlops-llm-governance.svg)

- **좌측 Tier 1 (레퍼런스 / `SELECT` 전용 정량 뷰)**: 원천 데이터 정제와 시계열 예측·오차율 계산을 담당하며, 게이트웨이 쪽에는 읽기 전용 요약 스냅샷만 전달합니다(쓰기·DDL 권한 없음).
- **우측 Tier 2 (`ModelPort Lite` 5-VM 실측 범위)**: 사내 사용자의 모든 LLM 요청을 단일 진입점에서 받아 **키 인증 → PII 차단 → 부서 격리 캐시 → 행 잠금 예산 예약 → 자동 폴백·감사 기록** 순서로 통제합니다.

---

## 2. 전체 인프라 아키텍처와 5단계 요청 파이프라인

학생 계정 쿼터(`8 vCPU / 16 GiB`) 안에서 단일 장애점을 최대한 줄이고 관측 계층을 격리하기 위해 **`Medium(2C/4G) × 3 + Small(1C/2G) × 2`** 5-VM 3계층으로 배치했습니다. Solid Cloud는 Security Group을 지원하지 않기 때문에(`securitygroupsenabled=false`), Docker의 `iptables` 우회를 방지하는 `network_mode: host`와 각 VM의 `ufw` 화이트리스트로 동-서(East-West) 트래픽을 통제했습니다.

![Solid Cloud 5-VM HA 3계층 아키텍처](docs/diagrams/architecture-5vm.svg)

| VM 이름 | 사양 (`vCPU / RAM`) | 사설 IP | 역할 및 주요 컴포넌트 |
|---|---:|---|---|
| `edge-app-1` | `Medium (2C / 4G)` | `192.168.10.10` | Keepalived VIP(`.100` MASTER) · Nginx(TLS 1.2/1.3, L7 LB) · FastAPI Gateway #1 |
| `edge-app-2` | `Medium (2C / 4G)` | `192.168.10.11` | Keepalived VIP(`.100` BACKUP) · Nginx(TLS 1.2/1.3, L7 LB) · FastAPI Gateway #2 |
| `data-core-1` | `Small (1C / 2G)` | `192.168.10.20` | PostgreSQL 16 Primary(`wal_level=replica`) · Redis 7(`256MB`) · 15분 백업 크론 |
| `data-core-2` | `Small (1C / 2G)` | `192.168.10.21` | PostgreSQL 16 비동기 Hot Standby(`pg_basebackup`, 실시간 WAL 복제) |
| `model-ops-1` | `Medium (2C / 4G)` | `192.168.10.30` | `mock-frontier`(:8001) · `mock-sllm`(:8002) · Prometheus(13타깃·21규칙) · Grafana(29패널) · k6 |

### 5단계 고정 요청 검문소 (`POST /v1/chat/completions`)

![ModelPort Lite 5단계 처리 과정 파이프라인](docs/diagrams/pipeline-5step.svg)

1. **Step 1. 부서 API 키 인증 (`401`)**: 평문 키 대신 SHA-256 해시만 DB(`api_keys`)와 대조합니다. 본문 파싱 전에 실행해 폐기된 키의 부하를 즉시 차단합니다.
2. **Step 2. 선행 PII 가드레일 (`422`)**: **반드시 캐시 조회보다 먼저** 실행합니다. 전각 문자·제로폭 공백을 정규화한 뒤 주민번호, 연락처, 이메일, Luhn 검증 15·16자리 카드번호(소수점 수치 제외), API 키 패턴이 탐지되면 DB·Redis·로그 어디에도 원문을 저장하지 않고 차단합니다.
3. **Step 3. 부서 격리 Redis 정확일치 캐시 (`HIT $0` / `BYPASS`)**: `mp:v1:{dept}:{model}:{policy_ver}:{sha256}` 키로 타 부서와의 캐시 공유를 차단합니다. Redis 장애 시에는 5초 서킷브레이커가 열려 캐시를 건너뜁니다. 실험에서는 `BYPASS` 응답을 확인했습니다.
4. **Step 4. PostgreSQL 동시성 예산 예약 (`429` / DB 장애 시 `503`)**: `SELECT ... FOR UPDATE` 행 잠금과 `CHECK (spent + reserved <= monthly_budget_usd)` 제약으로 동시 요청 폭주 시에도 한도 초과를 막습니다. DB 장애 시에는 무과금 호출 방지를 위해 Fail-Closed(`503`)로 동작합니다.
5. **Step 5. 모델 호출·자동 폴백 및 정산 (`200` / `502`)**: 주력 `frontier`가 `503`이나 타임아웃을 내면 경량 `sllm`으로 1회 자동 폴백하고, 실제 사용 토큰 기준으로 예약금을 정산한 뒤 원문 컬럼이 없는 append-only `audit_logs`에만 메타데이터를 남깁니다.

---

## 3. AI 요청과 운영 분석

첫 화면에서 **같은 질문 두 번 보내기**를 누르면 두 요청의 응답 시간과 비용을 비교할 수 있습니다. **경로 다시 보기**를 누르면 새 요청 없이 최근 응답이 거친 단계만 다시 강조합니다. 기기에서 동작 줄이기를 켜면 결과가 바로 표시됩니다.

[영상](docs/demo.mp4)에서 5초부터 답변 재사용, 14초부터 개인정보 검사, 21초부터 동시 요청 30건, 31초부터 운영 화면을 볼 수 있습니다. 43초부터는 [캐시 실험](evidence/w13_factorial_2x2.log)과 [장애 시험](scenarios/S1_failover_postmortem.md)의 결과를 비교합니다.

- **AI 요청**에서 부서와 모델을 선택하고 질문을 보냅니다. 같은 부서의 반복 질문, 개인정보가 포함된 질문, 월 한도가 낮은 인사팀의 동시 요청을 각각 시험할 수 있습니다.
- **운영 분석**에서는 어떤 부서의 예산에 주의가 필요한지 살펴보고, 관련 운영 문서와 표준 질문 양식을 찾을 수 있습니다. 수업에서 측정한 결과와 현재 로컬 요청을 구분해서 표시합니다.
- **판정 기준**은 API 응답에 맞췄습니다. 예산 시험은 성공·한도 초과·기타 실패를 구분하고, 캐시 응답 시간은 같은 질문의 첫 호출과 반복 호출이 짝을 이룬 경우에만 비교합니다.

[라이트 화면](evidence/console_paper_report.png) · [개인정보 차단과 예산 시험](evidence/console_graphite_live.png) · [전체 운영 화면](evidence/console_ops_insights.png)

화면은 [HTML 파일 하나](app/gateway/static/console.html)에 담았습니다. 외부 폰트나 차트 스크립트를 내려받지 않고, 스크립트와 스타일은 해시 기반 보안 정책으로 제한합니다. [화면 설계 기준](DESIGN.md) · [브라우저 검증](evidence/seed_design_dom_audit.json)

---

## 4. 주차별 수업 적용

한 학기 강의와 실습에서 다룬 개념들이 실제 설계와 코드, 실측 증빙 어디에 연결되는지 정리한 표입니다.

| 주차 | 수업에서 배운 핵심 원리 | 프로젝트에 적용한 방식 | 관련 코드 · 실측 증빙 |
|---|---|---|---|
| **W01** | 다중 서버 분할 트레이드오프, 사용자/관리 경로 분리, `curl -w` 지연 분해 | 사용자 HTTPS(`:443`)와 관리자 VPN(`:2201~2205`, `:3000`) 경로 분리; `curl -w`로 TLS(`~8~9.5ms`)와 업스트림 대기(`TTFB 381~469ms`) 병목 분리 | [`architecture-5vm.svg`](docs/diagrams/architecture-5vm.svg), [`request_timing.csv`](evidence/request_timing.csv) |
| **W02** | 할당 사양 vs 실사용량 비교, 4단계 웹 진단(프로세스→소켓→로컬→원격) | 5-VM 부하 중 CPU·RAM·Disk I/O 피크 계측(주 DB 14.82%, 대기 DB 14.76%) 및 4단계 진단 로그 기록 | [`w02_vm_resource_peaks.log`](evidence/w02_vm_resource_peaks.log), [`w02_4step_diag.log`](evidence/w02_4step_diag.log) |
| **W03** | SPOF 제거, Keepalived VRRP VIP 전환, VIP 소유자와 처리 노드 구분 | 단일 Edge 중단 시 `20초` 전면 불능(`Before`) vs VIP `.100` 구성 시 `/healthz 55/55` 응답 유지(`After`) 대조 | [`s1_before_single_edge.log`](evidence/s1_before_single_edge.log), [`s1_curl_probe.log`](evidence/s1_curl_probe.log) |
| **W04** | Nginx L7 리버스 프록시, 무상태 앱 확장 vs 상태 저장 Data 계층 이중화 | Nginx 경로별 속도 제한(`/admin/ 5r/s`, `/metrics 404`) + PostgreSQL 16 Primary→Standby 물리 스트리밍 복제 구성 | [`config/nginx/nginx.conf`](config/nginx/nginx.conf), [`pg_replication_failover.log`](evidence/pg_replication_failover.log) |
| **W05** | 웹 캐시 vs 데이터 캐시, `MISS→HIT` 짝 비교, 멀티테넌트 캐시 격리 | 인증·PII 우회를 막기 위해 Nginx 웹 캐시 배제; `dev MISS(369ms) → dev HIT(26.9ms, $0) → fin MISS(360ms)` 부서 격리 실측 | [`w05_cache_miss_vs_hit.log`](evidence/w05_cache_miss_vs_hit.log), [`app/gateway/cache.py`](app/gateway/cache.py) |
| **W06** | Prometheus Pull·`up` 지표, `PENDING→FIRING` 전이, Alertmanager 범위 구분 | 13/13 타깃 `up` 확인, `for: 1m` 경보의 `inactive→pending→firing` 시각 실측, Alertmanager 미배치 범위 명시 | [`s4_alert_transitions.log`](evidence/s4_alert_transitions.log), [`live_smoke_check.log`](evidence/live_smoke_check.log) |
| **W07** | 최소 권한, TLS 종료 지점과 내부 평문 경계, 민감정보 원문 미저장 | 5/5 VM `ufw` + TLS 종료 표 명시; DB 계정 3분리(`modelport_app` [`audit_logs` append-only] / `monitor` / `repl`); 감사 테이블 구조 확인 및 Redis 값의 합성 패턴 4종 검사 | [`02-app-role.sh`](app/gateway/sql/02-app-role.sh), [`s4_db_zero_raw_prompt.log`](evidence/s4_db_zero_raw_prompt.log) |
| **W08** | 인프라 진로 특강과 포트폴리오 구성 | 구성도와 설계 이유, 실패 원인, 수정 기록, 재현 절차 연결 | [설계 판단](docs/ADR.md) · [오류 교정 기록](ai-log.md) |
| **W09** | Terraform 선언적 IaC, `plan=0` 멱등성, `count` 수평 확장, `expunge=true` | 관리 자원 11개(기존 5개 확인 및 6개 추가), `detailed-exitcode=0` 무변경 확인, `edge_app` 2→3 확장 프리뷰(`exit 2`), `destroy`로 11개 정리 | [`terraform_plan_nochange.log`](evidence/terraform_plan_nochange.log), [`terraform_destroy_5vm.log`](evidence/terraform_destroy_5vm.log) |
| **W10** | 멀티스테이지 빌드, 레이어 캐시, 비루트 UID, 불변 이미지 커밋 라벨 | `cold 87s → cached 8s (-90.8%)`, `uid=10001`, 런타임 `pip/setuptools` 제거로 `CVE-2025-47273` 해소, OCI SHA 검증 | [`Dockerfile`](app/gateway/Dockerfile), [`docker_multistage_metrics.log`](evidence/docker_multistage_metrics.log) |
| **W11·12** | Liveness vs Readiness 분리, `Secret` base64 주의, 컨테이너 CPU 스로틀링 | `/healthz`(프로세스)와 `/readyz`(DB·Redis) 분리; cgroup v2 `0.25 vs 1.00 CPU` 실험으로 **`45.87 → 221.69 RPS (4.83×)`** 확인 | [`w13_cpu_throttling.log`](evidence/w13_cpu_throttling.log), [`docker-compose.edge.yml`](docker-compose.edge.yml) |
| **W13** | SLI/SLO 분리, Fast+Slow Burn 경보, 변인 통제 부하 실험(Closed/Open) | `110s` 시험 무오류(`0/3,556`)와 `30일 SLO 99.5% 미측정` 엄격 분리; **`2×2` 요인 실험** 및 Open-Model(`55 req/s`, `dropped=0`) 수행 | [`w13_factorial_2x2.log`](evidence/w13_factorial_2x2.log), [`k6_open_model.json`](evidence/k6_open_model.json) |
| **W14** | RPO/RTO 검증, 백업 변조 차단, AIOps 승인 분리, 7섹션·5 Whys 포스트모템 | `31,059`행 백업/복원(`RPO 3s / RTO 2s`, 변조 `exit 2`), PG16 Primary 중단→`12s` 무재기동 쓰기 복구, `PydanticAI` HITL 승인 게이트 | [`s1_backup_restore.log`](evidence/s1_backup_restore.log), [`scenarios/`](scenarios/), [`agent.py`](app/gateway/agent.py) |

![DevSecOps CI/CD 및 AIOps 승인 분리 흐름](docs/diagrams/devsecops-cicd.svg)

---

## 5. Solid Cloud 5-VM 실측 결과 요약

### 5.1 부하 실험 및 `2×2` 변인 통제 분석 (`2026-12-09`, `model-ops-1 → VIP 192.168.10.100`)

처음에는 `1 App · 캐시 OFF`와 `2 Apps · 캐시 ON`을 110초 동안 비교해 합산 개선 폭(`RPS +14.2%`, 평균 지연 `-34.6%`, 모의 단가 `-31.0%`)을 확인했고, 이후 **"캐시 덕분인지, 앱 서버를 2대로 늘린 덕분인지"** 조건별 차이를 확인하기 위해 매 실행 전 `Redis FLUSHDB`로 조건을 통제한 `2×2` 요인 실험(`75s`)을 추가로 수행했습니다.

| 실험 구분 | 총 처리 요청 | 처리량 (`RPS`) | 평균 지연 (`avg`) | `p95` 지연 | 시험 구간 오류 | 캐시 적중률 | 요청당 모의 단가 |
|---|---:|---:|---:|---:|---:|---:|---:|
| **110s Baseline** (`1 App · 캐시 OFF`) | `3,107건` | `28.05` | `413.62 ms` | `469.63 ms` | `0 / 3,107` | `0.00%` | `$0.000242739` |
| **110s Improved** (`2 Apps · 캐시 ON`, 합산) | **`3,556건`** | **`32.03 (+14.2%)`** | **`270.50 ms (-34.6%)`** | **`450.03 ms`** | **`0 / 3,556`** | **`34.39%`** | **`$0.000167498 (-31.0%)`** |
| `2×2` ① `1app_off` (통제 기준선) | `2,615건` | `34.40` | `409.36 ms` | `467.10 ms` | `0 / 2,615` | `0.00%` | `$0.000242` |
| `2×2` ② `1app_on` (**캐시 단독 효과**) | **`2,911건`** | **`38.39 (+11.6%)`** | **`288.30 ms (-29.6%)`** | `461.99 ms` | `0 / 2,911` | **`32.26%`** | **`$0.000170 (-29.8%)`** |
| `2×2` ③ `2app_off` (**앱 2대 확장 단독**) | `2,639건` | `34.96 (+1.6%)` | `401.54 ms (-1.9%)` | **`459.07 ms (-8.0ms)`** | `0 / 2,639` | `0.00%` | `$0.000242 (-0.2%)` |
| `2×2` ④ `2app_on` (두 변경 결합) | **`2,926건`** | **`38.70 (+12.5%)`** | **`282.84 ms (-30.9%)`** | **`451.94 ms (-15.2ms)`** | `0 / 2,926` | `31.61%` | `$0.000175 (-27.7%)` |

- **조건별 해석** · 앱 1대에서 캐시를 켰을 때 평균 지연은 29.6%, 모의 비용은 29.8% 줄었습니다. 앱을 2대로 늘렸을 때 p95는 캐시를 끈 경우 8.03ms, 켠 경우 10.05ms 짧아졌습니다. 각 조건을 한 번씩 실행했고, 증감률은 반올림 전 원본 수치로 계산했습니다. 당시 로그에는 마케팅·개발·재무팀, 현재 반복 실험 스크립트에는 개발·재무팀이 적혀 있어 부서별 부하가 동일한지는 확인할 수 없습니다.
- **판정 기준 분리**: 표의 `0 / 3,556`건은 110초 단기 부하 시험의 비-200 오류 건수이며, **30일 누적 가용성 SLO 목표(`99.5%`) 달성 여부는 30일 운영 데이터가 없는 학기 실습 특성상 '미측정'**으로 구분합니다.

![장애 때 채팅 성공률과 유출 키 차단을 확인한 과정](docs/diagrams/scenario-response.svg)

### 5.2 복합 장애(S1) · 보안 사고(S4) · DB 페일오버 실측 요약

| 시나리오 | 주입한 장애 / 공격 조건 | 5-VM 실측 결과 | 원본 증빙 |
|---|---|---|---|
| **S1 복합 장애** | `20 VU` 동시 채팅 중 `edge-app-1` 전체 중단 + `mock-frontier 503` 동시 주입 (`Before`: 단일 Edge `20s` 불능) | 내부 VIP `/healthz` **`55/55 HTTP 200`** · 실시간 채팅 **`881/905 (97.35%) HTTP 200`**(`5xx` 0건, 연결 초기화 15건·시간 초과 9건으로 성공률 목표 99% 미달) · `sllm` 자동 폴백 **`396건`** · 성공 응답 `p95 434.03ms` | [`S1_failover_postmortem.md`](scenarios/S1_failover_postmortem.md), [`s1_simultaneous_k6.json`](evidence/s1_simultaneous_k6.json) |
| **PG16 쓰기 복구** | 주 DB 중단 후 대기 서버를 수동으로 승격 | 중단 중 HTTP 503 관찰. 승격 완료까지 4초, 게이트웨이 재시작 없이 내부 VIP에서 첫 쓰기 성공까지 12초. 이어서 두 외부 경로의 쓰기 성공과 기존 데이터 5건 보존을 확인했습니다. | [복구 기록](evidence/pg_replication_failover.log) |
| **S4 보안 사고** | 합성 개인정보 시험과 유출 키 교체 | k6 검사 1,821/1,821 통과. 330건 중 78건은 개인정보 검사에서 차단했고 252건은 인증에서 거부된 것으로 추정했습니다. 교체 예정 시각 3초 후부터 집계한 구 키 요청 990건이 모두 401이었습니다. | [사고 기록](scenarios/S4_security_postmortem.md) · [k6 결과](evidence/s4_attack_output.log) |

### 5.3 FinOps 손익분기 모의 추정 (월 고정비 `$202` 가정)

임직원 5,000명(월 110만 건, 평균 1,200 토큰, 합성 단가 Frontier `$3.00/1M` · sLLM `$0.40/1M`) 모의 가정에서 동급 상용 클라우드 5-VM 고정비(`$202/월`)를 차감할 때, **경량 모델(sLLM) 오프로딩이 없는(0%) 보수적 조건 기준으로도 캐시 적중률이 `5.10%`만 넘으면 손익분기점을 통과**합니다. 목표 반복률 35%(5-VM 시험 적중률 `34.39%`)와 미스 트래픽 15% 경량 모델 오프로딩을 결합한 모의 시나리오에서는 월 API+인프라 총비용이 `$3,960.00`에서 **`$2,441.38`로 낮아져 월 `$1,518.62`(38.3%) 추정 순절감**이 산출됩니다([`docs/finops_analysis.md`](docs/finops_analysis.md)).

![FinOps 5-VM HA 캐시 적중률 × sLLM 오프로딩 민감도 및 손익분기 차트](docs/diagrams/finops-sensitivity.svg)

---

## 6. 구축하면서 겪은 시행착오와 해결 기록

[AI 활용 기록](ai-log.md)에 남긴 15개 사례 중 설계와 검증 과정에서 판단을 바꾼 여섯 가지를 추렸습니다.

1. **OpenSSH `Include` 우선순위 함정 (`99-` vs `00-`)**  
   처음에 `cloud-init`으로 `/etc/ssh/sshd_config.d/99-modelport-hardening.conf`를 넣어 패스워드 로그인을 막으려 했습니다. 그러나 OpenSSH는 **먼저 매칭된 설정값이 이기는(First-Match-Wins)** 구조라 앞선 `50-cloud-init.conf`에 의해 덮어써질 위험이 있었습니다. 파일명을 사전순 최우선인 `00-modelport-hardening.conf`로 바꾸고 5대 VM 모두에서 `sshd -T` 출력으로 실제 적용을 검증했습니다.
2. **Redis 다운 시 `redis-py` 기본 재시도로 요청당 `7.6초` 멈춤**  
   "Redis가 죽으면 캐시만 건너뛰면 된다"고 단순하게 생각했는데, 닫힌 포트로 단위 테스트를 돌려보니 `redis-py 8.x`의 기본 백오프 재시도 때문에 요청마다 `7.6초`씩 블로킹되었습니다. `Retry(NoBackoff(), 0)`과 `200ms` 소켓 타임아웃, 5초 인메모리 서킷브레이커를 조합해 장애 시 우회 지연을 **`0.25초` 이하**로 줄였습니다.
3. **소수점 숫자를 카드번호로 잘못 판단한 문제**
   4대 환경에서 카드 유형으로 분류한 140건에는 소수점 뒤의 숫자를 카드번호로 잘못 판단한 사례가 있었습니다. 소수점 경계 처리와 Luhn 검사를 추가하고 시험 입력을 조정했습니다. 5대 환경에서 카드 유형으로 분류한 건수는 12건입니다. 합성 소수점 회귀 시험에서도 같은 오탐이 재현되지 않았습니다.
4. **상태 점검에서 보이지 않은 실패 24건**
   장애 시험에서 905건 중 연결 초기화가 15건, 시간 초과가 9건이었습니다. 내부 VIP의 전환과 복귀가 영향을 줬을 가능성이 있지만 원인별 기여도는 측정하지 못했습니다. 복귀 시 재전환을 줄이는 `nopreempt` 설정은 후속 실험 대상으로 남겼습니다.
5. **같은 HTTP 422 응답의 서로 다른 원인**
   초기 콘솔 UI가 모든 `HTTP 422` 응답을 "개인정보 차단"으로 표시하는 바람에, 동일한 `Idempotency-Key`로 다른 본문을 보냈을 때 나는 `422 idempotency_payload_mismatch`까지 PII 차단 카운터가 올라가는 버그가 있었습니다. 서버 `error.type`별로 파이프라인 단계 표시와 카운터를 분리하고 Playwright 테스트로 고정했습니다.
6. **컨테이너 이미지 `CVE-2025-47273` 차단과 런타임 빌드 도구 제거**  
   GitHub Actions에서 `trivy image`를 차단 모드(`exit-code: 1`)로 켜자마자 베이스 이미지의 `setuptools 70.3.0` 취약점(`HIGH`)으로 빌드가 실패했습니다. 멀티스테이지 빌드의 최종 런타임 이미지에서는 패키지 설치 도구가 필요 없으므로 `pip`, `setuptools`, `wheel`을 아예 삭제해 취약점과 공격 표면을 함께 없앴습니다.

---

## 7. 남은 한계와 상용 환경 전환 시 보완 과제

이번 과제에서 **실제로 검증한 범위**와 **학생 쿼터·실습 기간 제약으로 남겨둔 한계**를 명확히 구분합니다.

1. **PostgreSQL 비동기(`async`) 복제와 수동 승격**: `data-core-2` Hot Standby와 게이트웨이 다중 호스트(`target_session_attrs=read-write`)로 `12초` 무재기동 복구를 확인했지만, 비동기 복제 특성상 Primary 급사 시 미전송 WAL 유실 가능성은 남습니다. 상용 전환 시 **Patroni + etcd 자동 승격**이 필요합니다.
2. **단일 Redis(`data-core-1`) 및 단일 관측 호스트(`model-ops-1`)**: `8 vCPU` 쿼터 안에서 DB 이중화를 우선하느라 Redis와 관측 스택은 단일 인스턴스로 두었습니다(Redis 중단 시 `BYPASS 200` 우회 확인).
3. **단일 Source NAT 포트포워딩 및 선점형 VRRP**: 캠퍼스 클라우드 단일 Source NAT IP 제약으로 외부 `:443`은 `edge-app-1`, `:8443`은 `edge-app-2`로 정적 포워딩되어 **외부 `:443` 단일 엔드포인트 자동 전환은 검증하지 않았으며**, Keepalived VIP 자동 전환은 내부망(`192.168.10.100`)에서 실측했습니다. 상용 환경에서는 클라우드 매니지드 **ALB/NLB**로 대체합니다.
4. **노드 로컬 인메모리 보조 뷰(`node_local_in_memory`)**: 예산·감사 원장은 PostgreSQL에 영속 저장되지만, 콘솔의 런타임 운영 메모와 `X-Workflow-ID` 호출 카운터는 기존 5테이블 백업 증빙 보존을 위해 각 게이트웨이 프로세스 메모리에만 유지됩니다.
5. **30일 가용성 SLO 미측정 및 Alertmanager 미배치**: 단기 k6 부하 결과로 30일 SLO(`99.5%`) 달성을 단정하지 않으며, 경보는 Prometheus `FIRING`과 Grafana 패널까지만 검증했습니다(외부 Slack/PagerDuty 연동은 Alertmanager 추가 대상).

---

## 8. 로컬 시연 방법 및 문서 안내

Python 3.12~3.13 환경에서 저장소 루트 또는 압축을 푼 학번 폴더로 이동해 1~2단계를 실행합니다. 첫 화면에서 **같은 질문 두 번 보내기**를 누른 뒤 **기능 체험**에서 개인정보 검사와 예산 한도를 확인하세요. **운영 분석**에는 부서별 원장과 알림 근거가 표시됩니다.

`--demo`는 모의 모델 2개, 임시 SQLite와 메모리 캐시를 사용합니다. 관리자 기능은 합성 데모 키 `modelport-local-demo`로 연결합니다. 터미널에서 Ctrl+C를 누르면 시연이 끝나고 임시 원장이 초기화됩니다. 시연 중에는 3~4단계를 별도 터미널에서 실행하세요.

```bash
# 1. 패키지 설치 및 전체 자동 테스트 (단위·동시성·보안·SEED Doctor·운영 허브·HITL 80건 통과)
python -m pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python -m pytest -v

# 2. 모의 모델 2개와 게이트웨이를 함께 실행합니다.
#    -> 브라우저에서 http://127.0.0.1:8000/ 접속
python scripts/run_live_local.py --demo

# 3. 선택 사항. 설치된 Chrome과 Python playwright가 필요합니다.
# Chrome Playwright 기반 SEED v3 DOM 토큰 감사(<=12색·<=7타이포·<=4반경·0 CSP 오류) 및 캡처 갱신
python scripts/audit_seed_design.py

# 4. 5-VM HA($202/월) FinOps 손익분기 민감도 분석 및 차트 재생성
python scripts/analyze_finops.py --baseline evidence/k6_baseline.json --improved evidence/k6_improved.json --out docs/finops_analysis.md --svg docs/diagrams/finops-sensitivity.svg
```

### 주요 문서 바로가기

| 문서 | 설명 |
|---|---|
| **[`docs/REPORT.md`](docs/REPORT.md)** · **[`docs/REPORT.pdf`](docs/REPORT.pdf)** | 기획·설계·구축·실측 수치·보안·AI 활용·FinOps·시나리오 전체 최종 보고서 (MD/PDF 1:1 동일) |
| **[`docs/ADR.md`](docs/ADR.md)** | `ADR-001 ~ ADR-007` 아키텍처 의사결정 기록 (기각한 대안과 되돌림 기준 포함) |
| **[`scenarios/S1_failover_postmortem.md`](scenarios/S1_failover_postmortem.md)** | 시나리오 S1 복합 장애 및 PG16 페일오버 W14 포스트모템 (`5 Whys` · `Terraform diff` 수록) |
| **[`scenarios/S4_security_postmortem.md`](scenarios/S4_security_postmortem.md)** | 시나리오 S4 PII 유출 시도 및 API 키 로테이션 W14 포스트모템 (`5 Whys` · `Terraform diff` 수록) |
| **[`docs/finops_analysis.md`](docs/finops_analysis.md)** | 5,000명 규모 월간 비용 모델링 및 5-VM HA(`$202/월`) 손익분기(`5.10%`) 분석 |
| **[`DESIGN.md`](DESIGN.md)** · **[`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md)** | 당근 SEED v3 정적 토큰(`Apache-2.0`) 및 Lucide 아이콘(`ISC`) 적용 디자인 시스템 명세 |
| **[`ai-log.md`](ai-log.md)** | 멀티 AI 역할 분담, `.claude/settings.json` 권한 하네스, AI 오류 포착·교정 15건 상세 로그 |
| **[`docs/INTERVIEW_FAQ.md`](docs/INTERVIEW_FAQ.md)** | 설계 트레이드오프 심화 질의응답 10선 및 3분 라이브 시연 순서 |
| **[`THIRD_PARTY.md`](THIRD_PARTY.md)** | 사용 오픈소스 패키지·컨테이너·디자인 자산 라이선스 및 공개 아키텍처 참고 출처 고지 |

### 저장소 디렉터리 구조

```text
modelport-lite/
├─ README.md · DESIGN.md · SPEC.md · CLAUDE.md · AGENTS.md · ai-log.md · THIRD_PARTY.md
├─ .claude/settings.json        # W14 개발 시점 CLI 권한 통제 (deny / ask / allow)
├─ .github/workflows/ci.yml     # Gitleaks · Terraform/Trivy/OPA/Promtool · Docker/Trivy · Pytest(80) · PG16(2)
├─ terraform/                   # Solid Cloud CloudStack ~> 0.5.0 5-VM HA 모듈, cloud-init(00- SSH), UFW
├─ policy/                      # OPA Conftest 화이트리스트 정책(R1~R5) 및 정상/위반 테스트 픽스처
├─ app/                         # FastAPI 게이트웨이(5단계 처리 과정·OpsHub·PydanticAI HITL·SEED v3 콘솔) & Mock LLM
├─ config/                      # Nginx · Keepalived · Prometheus(13타깃·21규칙) · Grafana(5섹션 29패널)
├─ docker-compose*.yml          # 로컬 통합 및 5-VM 역할별(edge / data / data-standby / ops) Compose
├─ scripts/                     # 클라우드 배포·실측·백업/복원·SEED DOM 감사·PDF 빌드·제출 ZIP 패키징
├─ tests/                       # 단위(80건) · 실 PG16 동시성 통합(2건) · Promtool(5건) · k6 부하/보안 스크립트
├─ docs/                        # REPORT.md/pdf · ADR.md · finops_analysis.md · diagrams/(SVG 5종)
├─ scenarios/                   # S1 · S4 W14 표준 포스트모템
└─ evidence/                    # 5-VM 실측 원시 로그·JSON·캡처 43종 + 4-VM v1 보존 아카이브(12종)
```
