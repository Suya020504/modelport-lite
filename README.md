# ModelPort Lite

> 사내 생성형 AI 도입 시 발생하는 **예산 초과·개인정보 유출·업스트림 장애**를 앞단에서 통제하는 L7 AI 게이트웨이 및 5-VM 이중화 인프라 구축 프로젝트 (내부 VIP · PG16 Standby 전환 검증)  
> **단국대학교 2026-2 「인프라 설계 및 구축」 기말 개인 과제** · **GitHub**: `https://github.com/Suya020504/modelport-lite` · **CI**: [GitHub Actions (5/5 통과)](https://github.com/Suya020504/modelport-lite/actions)

기업에서 부서마다 외부 LLM API 키를 직접 발급해 쓰면 세 가지 문제가 바로 생깁니다.
1. **예산 통제 불가**: 같은 질문이 반복 호출되고, 동시 요청이 몰릴 때 부서 월 한도를 넘겨 과금됩니다.
2. **민감정보 유출**: 프롬프트에 포함된 주민등록번호·연락처·사내 API 키가 외부 모델이나 내부 캐시·로그에 남습니다.
3. **단일 장애점(SPOF)**: 게이트웨이 서버 한 대나 주력 모델, DB가 멈추면 전체 업무가 중단됩니다.

한 학기(W01~W14) 동안 배운 네트워크 격리, Keepalived·Nginx 이중화, Redis 데이터 캐시, PostgreSQL 스트리밍 복제, Terraform IaC, Prometheus·Grafana 관측성, DevSecOps 파이프라인을 하나의 서비스로 엮어 **Solid Cloud 2.0 5-VM(`8 vCPU / 16 GiB`)** 환경에서 직접 구축하고 부하·장애·보안 실험으로 검증했습니다.

> **안내 사항**
> - 저장소의 모든 부서·API 키·프롬프트·단가표·원자재 시황 수치는 **100% 합성(Synthetic) 데이터**이며, 실제 개인정보나 운영 비밀키는 코드·문서·Git 이력 어디에도 없습니다.
> - 문서에 기록된 `10.0.1.105`(캠퍼스/VPN NAT)와 `192.168.10.0/24`(격리망)는 외부 인터넷에서 라우팅되지 않는 **RFC 1918 사설 대역**이며, 측정 종료 직후 `terraform destroy`(`expunge=true`, 11/11 리소스 영구 반납, 잔여 State 0개)로 클라우드 자원을 모두 정리했습니다. (직전 4-VM v1 측정본은 [`evidence/4vm_baseline_archive/`](evidence/4vm_baseline_archive/)에 분리 보존)

---

## 목차
1. [왜 이 구조로 설계했나 (정량 예측 뷰와 LLM 게이트웨이 분리)](#1-왜-이-구조로-설계했나-정량-예측-뷰와-llm-게이트웨이-분리)
2. [전체 인프라 아키텍처와 5단계 요청 파이프라인](#2-전체-인프라-아키텍처와-5단계-요청-파이프라인)
3. [데이터 분석 대시보드 콘솔 및 운영 인사이트 허브 (SEED v3 · Lucide · 7종 인라인 SVG 시각화)](#3-데이터-분석-대시보드-콘솔-및-운영-인사이트-허브-seed-v3--lucide--7종-인라인-svg-시각화)
4. [주차별 수업(W01~W14) 학습 원리 적용 정리](#4-주차별-수업w01w14-학습-원리-적용-정리)
5. [Solid Cloud 5-VM 실측 결과 요약](#5-solid-cloud-5-vm-실측-결과-요약)
6. [구축하면서 겪은 시행착오와 해결 기록](#6-구축하면서-겪은-시행착오와-해결-기록)
7. [남은 한계와 상용 환경 전환 시 보완 과제](#7-남은-한계와-상용-환경-전환-시-보완-과제)
8. [로컬 30초 실행 방법 및 문서 안내](#8-로컬-30초-실행-방법-및-문서-안내)

---

## 1. 왜 이 구조로 설계했나 (정량 예측 뷰와 LLM 게이트웨이 분리)

사내 업무에 AI를 붙일 때 가장 흔히 범하는 실수는 **수치 계산과 자연어 요약을 하나의 LLM 프롬프트에 한꺼번에 맡기는 것**입니다. 제조·식품(CPG) 기업의 원자재 구매나 재무 원가 분석처럼 숫자 정확도가 중요한 업무에서는 시계열 예측·오차율(`MAPE`)·변수 기여도를 결정론적 데이터 파이프라인에서 먼저 계산해 **`SELECT` 전용 뷰**로만 노출하고, LLM은 검증된 정량 지표를 바탕으로 보고서 초안을 정리하는 계층으로 분리해야 임의 산술로 인한 수치 환각 위험을 줄이고 원천 DB 변경 사고를 방지할 수 있습니다([`docs/ADR.md`](docs/ADR.md) `ADR-007`).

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

![ModelPort Lite 5단계 검문소 파이프라인](docs/diagrams/pipeline-5step.svg)

1. **Step 1. 부서 API 키 인증 (`401`)**: 평문 키 대신 SHA-256 해시만 DB(`api_keys`)와 대조합니다. 본문 파싱 전에 실행해 폐기된 키의 부하를 즉시 차단합니다.
2. **Step 2. 선행 PII 가드레일 (`422`)**: **반드시 캐시 조회보다 먼저** 실행합니다. 전각 문자·제로폭 공백을 정규화한 뒤 주민번호, 연락처, 이메일, Luhn 검증 15·16자리 카드번호(소수점 수치 제외), API 키 패턴이 탐지되면 DB·Redis·로그 어디에도 원문을 저장하지 않고 차단합니다.
3. **Step 3. 부서 격리 Redis 정확일치 캐시 (`HIT $0` / `BYPASS`)**: `mp:v1:{dept}:{model}:{policy_ver}:{sha256}` 키로 타 부서와의 캐시 공유를 차단합니다. Redis 장애 시에는 5초 서킷브레이커가 열려 `250ms` 안에 캐시를 건너뛰고 정상 응답합니다.
4. **Step 4. PostgreSQL 동시성 예산 예약 (`429` / DB 장애 시 `503`)**: `SELECT ... FOR UPDATE` 행 잠금과 `CHECK (spent + reserved <= monthly_budget_usd)` 제약으로 동시 요청 폭주 시에도 한도 초과를 막습니다. DB 장애 시에는 무과금 호출 방지를 위해 Fail-Closed(`503`)로 동작합니다.
5. **Step 5. 모델 호출·자동 폴백 및 정산 (`200` / `502`)**: 주력 `frontier`가 `503`이나 타임아웃을 내면 경량 `sllm`으로 1회 자동 폴백하고, 실제 사용 토큰 기준으로 예약금을 정산한 뒤 원문 컬럼이 없는 append-only `audit_logs`에만 메타데이터를 남깁니다.

---

## 3. 데이터 분석 대시보드 콘솔 및 운영 인사이트 허브 (SEED v3 · Lucide · 7종 인라인 SVG 시각화)

별도 프론트엔드 빌드 도구나 외부 차트 라이브러리·CDN 없이 단일 파일([`app/gateway/static/console.html`](app/gateway/static/console.html))로 동작하는 관측·제어 대시보드입니다. `default-src 'none'`과 SHA-256 해시 기반 CSP를 유지하기 위해 오픈소스 **당근 SEED Design System v3**(`@seed-design/css`, `Apache-2.0`)의 시맨틱 토큰 서브셋과 **Lucide Icons**(`v0.469.0`, `ISC`) `24×24` 인라인 스트로크 아이콘을 정적 코드로 이식했습니다([`DESIGN.md`](DESIGN.md)).

- **비대칭 12컬럼 레이아웃과 7종 인라인 SVG 차트**: 카드 나열 대신 ① 요청별 지연 막대·이동평균 추세선(`500ms` SLO 선), ② 5단계 처리량 퍼널, ③ `270°` 손익분기(`5.10%`) 게이지, ④ 비용 귀속 워터폴, ⑤ 정렬 가능한 부서 예산 불릿 테이블·30셀 행 잠금 히트맵, ⑥ CPG `SELECT` 정량 예측 팬 차트·SHAP 기여도 바(`ADR-007`), ⑦ `2×2` 실험 비교 막대·PII 파레토 차트를 인라인 SVG로 구성했습니다.
- **브라우저 DOM 계산 스타일 감사 ([`scripts/audit_seed_design.py`](scripts/audit_seed_design.py))**: Playwright로 렌더링된 전체 요소를 계측해 고유 색상을 기존 `26~27색`에서 **테마당 `12색`**, 글자 크기를 `12종`(반픽셀 포함)에서 **`7종` 정수 스케일**, 모서리 반경을 `6종`에서 **`3~4종`**으로 유지했습니다(인라인 `style` 0건, CSP·콘솔 오류 0건, 외부 요청 0건, 6개 전경 토큰×`layer`/`subtle` 표면 및 솔리드 버튼 조합 WCAG AA `>= 4.5:1` 통과, 라이선스 및 비제휴 고지는 [`THIRD_PARTY.md`](THIRD_PARTY.md) 수록).
- **오류 유형 분리와 운영 3축 연동**: 같은 `HTTP 422`라도 개인정보 차단(`pii_detected`)과 멱등성 키 본문 충돌(`idempotency_payload_mismatch`)을 단계 퍼널과 카운터에서 엄격히 구분합니다. `[정량 예측 · 인사이트]` 탭에서는 규칙 기반 **운영 브리핑**(`/v1/ops/briefing`), 출처 문서(`ADR-001~007`, 포스트모템)를 인용하는 **엔지니어링 세컨드 브레인**(`/v1/brain/entries`), 5단계 검문소를 우회하지 않는 **부서 표준 워크플로우 카탈로그**(`/v1/recommendations/workflows`)가 한 화면에서 연동됩니다.

| 라이트 모드 (`실시간 관측 · 제어` 탭) | 다크 모드 (`실시간 관측 · 제어` 탭) |
|---|---|
| ![ModelPort Lite Analytics Observatory Light](evidence/console_paper_report.png) | ![ModelPort Lite Analytics Observatory Dark](evidence/console_graphite_live.png) |

![ModelPort Lite 정량 예측 · 인사이트 탭 — CPG 시계열 팬 차트 · 2x2 통제 실험 · PII 파레토 · 운영 브리핑 · 세컨드 브레인 · 표준 워크플로우](evidence/console_ops_insights.png)

---

## 4. 주차별 수업(W01~W14) 학습 원리 적용 정리

한 학기 강의와 실습에서 다룬 개념들이 실제 설계와 코드, 실측 증빙 어디에 연결되는지 정리한 표입니다.

| 주차 | 수업에서 배운 핵심 원리 | 프로젝트에 적용한 방식 | 관련 코드 · 실측 증빙 |
|---|---|---|---|
| **W01** | 다중 서버 분할 트레이드오프, 사용자/관리 경로 분리, `curl -w` 지연 분해 | 사용자 HTTPS(`:443`)와 관리자 VPN(`:2201~2205`, `:3000`) 경로 분리; `curl -w`로 TLS(`~8~9.5ms`)와 업스트림 대기(`TTFB 381~469ms`) 병목 분리 | [`architecture-5vm.svg`](docs/diagrams/architecture-5vm.svg), [`request_timing.csv`](evidence/request_timing.csv) |
| **W02** | 할당 사양 vs 실사용량 비교, 4단계 웹 진단(프로세스→소켓→로컬→원격) | 5-VM 부하 중 CPU·RAM·Disk I/O 피크 계측(Primary `14.82%` ↔ Standby `14.76%` WAL 디스크 동조 확인) 및 4단계 진단 로그 기록 | [`w02_vm_resource_peaks.log`](evidence/w02_vm_resource_peaks.log), [`w02_4step_diag.log`](evidence/w02_4step_diag.log) |
| **W03** | SPOF 제거, Keepalived VRRP VIP 전환, VIP 소유자와 처리 노드 구분 | 단일 Edge 중단 시 `20초` 전면 불능(`Before`) vs VIP `.100` 구성 시 `/healthz 55/55` 응답 유지(`After`) 대조 | [`s1_before_single_edge.log`](evidence/s1_before_single_edge.log), [`s1_curl_probe.log`](evidence/s1_curl_probe.log) |
| **W04** | Nginx L7 리버스 프록시, 무상태 앱 확장 vs 상태 저장 Data 계층 이중화 | Nginx 경로별 속도 제한(`/admin/ 5r/s`, `/metrics 404`) + PostgreSQL 16 Primary→Standby 물리 스트리밍 복제 구성 | [`config/nginx/nginx.conf`](config/nginx/nginx.conf), [`pg_replication_failover.log`](evidence/pg_replication_failover.log) |
| **W05** | 웹 캐시 vs 데이터 캐시, `MISS→HIT` 짝 비교, 멀티테넌트 캐시 격리 | 인증·PII 우회를 막기 위해 Nginx 웹 캐시 배제; `dev MISS(369ms) → dev HIT(26.9ms, $0) → fin MISS(360ms)` 부서 격리 실측 | [`w05_cache_miss_vs_hit.log`](evidence/w05_cache_miss_vs_hit.log), [`app/gateway/cache.py`](app/gateway/cache.py) |
| **W06** | Prometheus Pull·`up` 지표, `PENDING→FIRING` 전이, Alertmanager 범위 구분 | 13/13 타깃 `up` 확인, `for: 1m` 경보의 `inactive→pending→firing` 시각 실측, Alertmanager 미배치 범위 명시 | [`s4_alert_transitions.log`](evidence/s4_alert_transitions.log), [`live_smoke_check.log`](evidence/live_smoke_check.log) |
| **W07** | 최소 권한, TLS 종료 지점과 내부 평문 경계, 민감정보 원문 미저장 | 5/5 VM `ufw` + TLS 종료 표 명시; DB 계정 3분리(`modelport_app` [`audit_logs` append-only] / `monitor` / `repl`); DB·Redis 원문 `0건` 전수 스캔 | [`02-app-role.sh`](app/gateway/sql/02-app-role.sh), [`s4_db_zero_raw_prompt.log`](evidence/s4_db_zero_raw_prompt.log) |
| **W08** | IaaS 책임 공유 모델, OpenSSH first-match-wins, Shift-Left CI | `50-cloud-init.conf`보다 앞서는 `00-modelport-hardening.conf` 적용; 푸시마다 5개 보안·테스트 잡 자동 검증 | [`cloud-init.tftpl`](terraform/templates/cloud-init.tftpl), [`.github/workflows/ci.yml`](.github/workflows/ci.yml) |
| **W09** | Terraform 선언적 IaC, `plan=0` 멱등성, `count` 수평 확장, `expunge=true` | 11/11 리소스 코드 배포, `detailed-exitcode=0` 무변경 확인, `edge_app` 2→3 확장 프리뷰(`exit 2`), `destroy 41s` 정리 | [`terraform_plan_nochange.log`](evidence/terraform_plan_nochange.log), [`terraform_destroy_5vm.log`](evidence/terraform_destroy_5vm.log) |
| **W10** | 멀티스테이지 빌드, 레이어 캐시, 비루트 UID, 불변 이미지 커밋 라벨 | `cold 87s → cached 8s (-90.8%)`, `uid=10001`, 런타임 `pip/setuptools` 제거로 `CVE-2025-47273` 해소, OCI SHA 검증 | [`Dockerfile`](app/gateway/Dockerfile), [`docker_multistage_metrics.log`](evidence/docker_multistage_metrics.log) |
| **W11·12** | Liveness vs Readiness 분리, `Secret` base64 주의, 컨테이너 CPU 스로틀링 | `/healthz`(프로세스)와 `/readyz`(DB·Redis) 분리; cgroup v2 `0.25 vs 1.00 CPU` 실험으로 **`45.87 → 221.69 RPS (4.83×)`** 확인 | [`w13_cpu_throttling.log`](evidence/w13_cpu_throttling.log), [`docker-compose.edge.yml`](docker-compose.edge.yml) |
| **W13** | SLI/SLO 분리, Fast+Slow Burn 경보, 변인 통제 부하 실험(Closed/Open) | `110s` 시험 무오류(`0/3,556`)와 `30일 SLO 99.5% 미측정` 엄격 분리; **`2×2` 요인 실험** 및 Open-Model(`55 req/s`, `dropped=0`) 수행 | [`w13_factorial_2x2.log`](evidence/w13_factorial_2x2.log), [`k6_open_model.json`](evidence/k6_open_model.json) |
| **W14** | RPO/RTO 검증, 백업 변조 차단, AIOps 승인 분리, 7섹션·5 Whys 포스트모템 | `31,059`행 백업/복원(`RPO 3s / RTO 2s`, 변조 `exit 2`), PG16 Primary 중단→`12s` 무재기동 쓰기 복구, `PydanticAI` HITL 승인 게이트 | [`s1_backup_restore.log`](evidence/s1_backup_restore.log), [`scenarios/`](scenarios/), [`agent.py`](app/gateway/agent.py) |

![DevSecOps CI/CD 및 AIOps 승인 분리 흐름](docs/diagrams/devsecops-cicd.svg)

---

## 5. Solid Cloud 5-VM 실측 결과 요약

### 5.1 부하 실험 및 `2×2` 변인 통제 분석 (`2026-12-09`, `model-ops-1 → VIP 192.168.10.100`)

처음에는 `1 App · 캐시 OFF`와 `2 Apps · 캐시 ON`을 110초 동안 비교해 합산 개선 폭(`RPS +14.2%`, 평균 지연 `-34.6%`, 모의 단가 `-31.3%`)을 확인했고, 이후 **"캐시 덕분인지, 앱 서버를 2대로 늘린 덕분인지"** 인과관계를 분리하기 위해 매 실행 전 `Redis FLUSHDB`로 조건을 통제한 `2×2` 요인 실험(`75s`)을 추가로 수행했습니다.

| 실험 구분 | 총 처리 요청 | 처리량 (`RPS`) | 평균 지연 (`avg`) | `p95` 지연 | 시험 구간 오류 | 캐시 적중률 | 요청당 모의 단가 |
|---|---:|---:|---:|---:|---:|---:|---:|
| **110s Baseline** (`1 App · 캐시 OFF`) | `3,107건` | `28.05` | `413.62 ms` | `469.63 ms` | `0 / 3,107` | `0.00%` | `$0.000243` |
| **110s Improved** (`2 Apps · 캐시 ON`, 합산) | **`3,556건`** | **`32.03 (+14.2%)`** | **`270.50 ms (-34.6%)`** | **`450.03 ms`** | **`0 / 3,556`** | **`34.39%`** | **`$0.000167 (-31.3%)`** |
| `2×2` ① `1app_off` (통제 기준선) | `2,615건` | `34.40` | `409.36 ms` | `467.10 ms` | `0 / 2,615` | `0.00%` | `$0.000242` |
| `2×2` ② `1app_on` (**캐시 단독 효과**) | **`2,911건`** | **`38.39 (+11.6%)`** | **`288.30 ms (-29.6%)`** | `461.99 ms` | `0 / 2,911` | **`32.26%`** | **`$0.000170 (-29.8%)`** |
| `2×2` ③ `2app_off` (**앱 2대 확장 단독**) | `2,639건` | `34.96 (+1.6%)` | `401.54 ms (-1.9%)` | **`459.07 ms (-8.0ms)`** | `0 / 2,639` | `0.00%` | `$0.000242 (0.0%)` |
| `2×2` ④ `2app_on` (두 변경 결합) | **`2,926건`** | **`38.70 (+12.5%)`** | **`282.84 ms (-30.9%)`** | **`451.94 ms (-15.2ms)`** | `0 / 2,926` | `31.61%` | `$0.000175 (-27.7%)` |

- **실험 해석 (단일 시행 관측 기준)**: 이번 75초 통제 실험에서 평균 지연 단축(`-29.6%`)과 비용 절감(`-29.8%`)은 **Redis 데이터 캐시** 구간에서 크게 관측되었고, **앱 2대 수평 확장**은 I/O 대기 비중이 큰 60 VU 구간에서 평균 지연보다 **꼬리 지연(`p95` 확장 단독 관측 차이 `-8.0~10.1ms`, 두 변경 결합 시 `-15.2ms`) 완화와 S1 서버 장애 시 내부 VIP 자동 전환 이중화**(전환 순간 `24/905건` TCP 리셋 제외; 외부 `:443` 자동 전환은 단일 NAT 정적 포워딩 제약으로 미검증)에 기여했습니다.
- **판정 기준 분리**: 표의 `0 / 3,556`건은 110초 단기 부하 시험의 비-200 오류 건수이며, **30일 누적 가용성 SLO 목표(`99.5%`) 달성 여부는 30일 운영 데이터가 없는 학기 실습 특성상 '미측정'**으로 구분합니다.

### 5.2 복합 장애(S1) · 보안 사고(S4) · DB 페일오버 실측 요약

| 시나리오 | 주입한 장애 / 공격 조건 | 5-VM 실측 결과 | 원본 증빙 |
|---|---|---|---|
| **S1 복합 장애** | `20 VU` 동시 채팅 중 `edge-app-1` 전체 중단 + `mock-frontier 503` 동시 주입 (`Before`: 단일 Edge `20s` 불능) | 내부 VIP `/healthz` **`55/55 HTTP 200`** · 실시간 채팅 **`881/905 (97.35%) HTTP 200`**(`5xx` 0건, VRRP 전환 순간 TCP reset `24건 2.65%`) · `sllm` 자동 폴백 **`396건`** · 성공 응답 `p95 434.03ms` | [`S1_failover_postmortem.md`](scenarios/S1_failover_postmortem.md), [`s1_simultaneous_k6.json`](evidence/s1_simultaneous_k6.json) |
| **PG16 페일오버** | `data-core-1` Primary 단독 강제 중단 후 `data-core-2` `pg_promote(true, 60)` 실행 | 중단 직후 Fail-Closed `503`(무과금 호출 0건) → **`4초` 만에 Standby 승격** → 게이트웨이 재기동 없이(`target_session_attrs=read-write`) **`12초` 만에 양쪽 Edge 쓰기 자동 복구** (`5/5` 사전 카나리 무손실) | [`pg_replication_failover.log`](evidence/pg_replication_failover.log) |
| **S4 보안 사고** | 합성 PII 5종 대량 주입 + 유출 API 키 악용 중 20초 시점 키 로테이션(`/rotate`) | k6 체크 **`1,821/1,821 (100%)`** · PII `200` 통과 **`0건`** · 카드 오탐 **`0건`** · DB/Redis 원문 저장 **`0건`** · 로테이션 `< 1초` 내 구 키 **`990/990` 전량 `401`** · 경보 `inactive→pending→firing` 실측 | [`S4_security_postmortem.md`](scenarios/S4_security_postmortem.md), [`s4_attack_output.log`](evidence/s4_attack_output.log) |

### 5.3 FinOps 손익분기 모의 추정 (월 고정비 `$202` 가정)

임직원 5,000명(월 110만 건, 평균 1,200 토큰, 합성 단가 Frontier `$3.00/1M` · sLLM `$0.40/1M`) 모의 가정에서 동급 상용 클라우드 5-VM 고정비(`$202/월`)를 차감할 때, **경량 모델(sLLM) 오프로딩이 없는(0%) 보수적 조건 기준으로도 캐시 적중률이 `5.10%`만 넘으면 손익분기점을 통과**합니다. 목표 반복률 35%(5-VM 시험 적중률 `34.39%`)와 미스 트래픽 15% 경량 모델 오프로딩을 결합한 모의 시나리오에서는 월 API+인프라 총비용이 `$3,960.00`에서 **`$2,441.38`로 낮아져 월 `$1,518.62`(38.3%) 추정 순절감**이 산출됩니다([`docs/finops_analysis.md`](docs/finops_analysis.md)).

![FinOps 5-VM HA 캐시 적중률 × sLLM 오프로딩 민감도 및 손익분기 차트](docs/diagrams/finops-sensitivity.svg)

---

## 6. 구축하면서 겪은 시행착오와 해결 기록

AI 도구를 활용해 빠르게 프로토타입을 만들었지만, 실제 클라우드 배포와 브라우저·부하 검증 과정에서 AI가 놓치거나 잘못 제안한 지점이 **14건** 나왔습니다(전체 기록은 [`ai-log.md`](ai-log.md) 수록). 그중 가장 많이 배운 여섯 가지 사례입니다.

1. **OpenSSH `Include` 우선순위 함정 (`99-` vs `00-`)**  
   처음에 `cloud-init`으로 `/etc/ssh/sshd_config.d/99-modelport-hardening.conf`를 넣어 패스워드 로그인을 막으려 했습니다. 그러나 OpenSSH는 **먼저 매칭된 설정값이 이기는(First-Match-Wins)** 구조라 앞선 `50-cloud-init.conf`에 의해 덮어써질 위험이 있었습니다. 파일명을 사전순 최우선인 `00-modelport-hardening.conf`로 바꾸고 5대 VM 모두에서 `sshd -T` 출력으로 실제 적용을 검증했습니다.
2. **Redis 다운 시 `redis-py` 기본 재시도로 요청당 `7.6초` 멈춤**  
   "Redis가 죽으면 캐시만 건너뛰면 된다"고 단순하게 생각했는데, 닫힌 포트로 단위 테스트를 돌려보니 `redis-py 8.x`의 기본 백오프 재시도 때문에 요청마다 `7.6초`씩 블로킹되었습니다. `Retry(NoBackoff(), 0)`과 `200ms` 소켓 타임아웃, 5초 인메모리 서킷브레이커를 조합해 장애 시 우회 지연을 **`0.25초` 이하**로 줄였습니다.
3. **1차 S4 보안 실험에서 나타난 카드번호 `140건` 오탐**  
   4-VM 1차 실험 로그를 대조하다가 `audit_logs`의 `card` 차단이 예상보다 훨씬 많은 `140건` 찍힌 것을 발견했습니다. 원인은 k6 스크립트의 `Math.random()` 소수점 문자열(`0.41118832...`) 뒤쪽 16자리가 우연히 카드 정규식에 걸린 것이었습니다. Luhn 체크섬(15·16자리) 검증과 소수점 인접 숫자 배제(`(?<![\d.])`)를 추가해 5-VM 재실험에서는 오탐을 **`0건`**(`card 12건` 정탐)으로 잡았습니다.
4. **S1 동시 장애 중 `24/905건(2.65%)` VRRP TCP 소켓 리셋 규명**  
   내부 VIP `/healthz` 프로브는 `55/55` 모두 성공했지만, 20명이 동시에 채팅을 보내던 k6에서는 `24건(2.65%)`의 연결 끊김이 발생해 k6 임계값이 `FAIL`로 찍혔습니다. 타임스탬프를 초 단위로 대조해 보니 HTTP `5xx`가 아니라, `edge-app-1` 중단 시점과 복구 직후 Keepalived가 마스터를 다시 빼앗아 오는(선점형 Failback) 순간 진행 중이던 TCP 세션이 리셋된 현상이었습니다. 수치를 숨기지 않고 그대로 기록한 뒤, 재발 방지책으로 `nopreempt` 설정 diff를 포스트모템에 정리했습니다.
5. **콘솔 `HTTP 422` 오류 뭉뚱그림 및 마크다운 파서 버그**  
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

## 8. 로컬 30초 실행 방법 및 문서 안내

외부 유료 API 키나 클라우드 연결 없이도 로컬 PC에서 5단계 파이프라인, 동시성 행 잠금 시뮬레이션, 운영 인사이트 3축, SEED v3 브라우저 토큰 감사를 바로 재현할 수 있습니다.

```bash
# 1. 패키지 설치 및 전체 자동 테스트 (단위·동시성·보안·SEED Doctor·운영 허브·HITL 80건 통과)
pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python -m pytest -v

# 2. 로컬 서버 원클릭 실행 (Mock LLM 2종 + 게이트웨이 자동 기동)
#    -> 브라우저에서 http://127.0.0.1:8000/ 접속
python scripts/run_live_local.py

# 3. Chrome Playwright 기반 SEED v3 DOM 토큰 감사(<=12색·<=7타이포·<=4반경·0 CSP 오류) 및 캡처 갱신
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
| **[`ai-log.md`](ai-log.md)** | 멀티 AI 역할 분담, `.claude/settings.json` 권한 하네스, AI 오류 포착·교정 14건 상세 로그 |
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
├─ app/                         # FastAPI 게이트웨이(5단계 검문소·OpsHub·PydanticAI HITL·SEED v3 콘솔) & Mock LLM
├─ config/                      # Nginx · Keepalived · Prometheus(13타깃·21규칙) · Grafana(5섹션 29패널)
├─ docker-compose*.yml          # 로컬 통합 및 5-VM 역할별(edge / data / data-standby / ops) Compose
├─ scripts/                     # 클라우드 배포·실측·백업/복원·SEED DOM 감사·PDF 빌드·제출 ZIP 패키징
├─ tests/                       # 단위(80건) · 실 PG16 동시성 통합(2건) · Promtool(5건) · k6 부하/보안 스크립트
├─ docs/                        # REPORT.md/pdf · ADR.md · finops_analysis.md · diagrams/(SVG 5종)
├─ scenarios/                   # S1 · S4 W14 표준 포스트모템
└─ evidence/                    # 5-VM 실측 원시 로그·JSON·캡처 43종 + 4-VM v1 보존 아카이브(12종)
```
