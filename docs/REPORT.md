# ModelPort Lite · 사내 AI 요청의 보안과 비용 관리

> **단국대학교 2026학년도 2학기 「인프라 설계 및 구축」** · 기말 개인 과제
> Solid Cloud 2.0에 가상머신 5대를 배치했다. 주어진 8 vCPU와 메모리 16 GiB 안에서 애플리케이션 서버와 데이터베이스를 이중화했다.
> **설계 질문** · 같은 질문에 비용을 두 번 내지 않으려면 어떤 조건에서 답변을 재사용할 수 있을까? 서버가 정상으로 보일 때에도 사용자의 요청이 실패할 수 있을까?
> **실험 일자** · 2026년 12월 9일에 Solid Cloud에서 5대 구성을 시험했다. 종료 로그에서 Terraform 관리 자원 11개 삭제를 확인했다.
> **비교 자료** · 12월 8일에 측정한 4대 환경의 로그 12개는 `evidence/4vm_baseline_archive/`에 보존했다. 이 환경에서 기존 자원 삭제 완료 시점부터 서비스 준비까지 506초가 걸렸다.
> [공개 저장소](https://github.com/Suya020504/modelport-lite) · 로컬 시연 영상은 `docs/demo.mp4`에 수록했다.
> **데이터** · 실험에는 합성 질문과 모의 모델을 썼다. 비용은 프로젝트에서 가정한 단가로 계산했다.

---

## 한눈에 보는 실험 결과

| 항목 | 내용 |
|---|---|
| **목적** | 여러 부서가 같은 AI 서비스를 이용할 때 질문에 담긴 개인정보를 먼저 검사하고, 반복 호출과 예산 초과를 줄인다. 장애가 나면 대체 모델로 전환하고 실제로 완료된 요청을 센다. |
| **실습 환경** | 요청을 분산하는 서버 2대, 원장과 복제본을 두는 서버 2대, 모의 모델과 모니터링을 담당하는 서버 1대를 배치했다. |
| **우선순위** | 질문을 외부에 보내기 전에 개인정보를 차단한다. 남은 예산 안에서만 모델을 호출한다. 한 서버가 멈춰도 다른 서버가 이어받도록 구성했다. |
| **월 비용 예측** | 직원 5,000명, 월 110만 요청을 가정했다. 캐시 적중률 35%, 남은 토큰의 15%를 경량 모델에 보내는 조건에서 월 총비용은 2,441.38달러다. 월 고정비 202달러를 포함해 기준 비용 대비 38.3% 줄어든다. |
| **자동 검사** | 검증 기준 커밋 `79dc1aa`에서 GitHub Actions 5개 작업이 통과했다. 단위 시험 80건과 PostgreSQL 16 통합 시험 2건의 범위는 4장에 정리했다. 제출 버전의 추가 검사 결과는 README의 GitHub Actions에서 확인할 수 있다. |
| **비용과 응답 시간** | 앱 1대에서 캐시를 켰더니 75초 시험의 평균 지연이 409.36ms에서 288.30ms로 줄었다. 같은 부서의 반복 질문은 캐시로 처리했고 다른 부서의 동일 질문은 새로 처리했다. |
| **장애 대응** | 서버 한 대와 주력 모델에 동시에 장애를 주입했다. 내부 VIP 상태 점검 55회가 모두 성공했지만, 채팅은 905건 중 881건만 성공했다. 연결 초기화 15건과 시간 초과 9건으로 성공률은 97.35%였다. DB 장애 시험에서는 대기 서버를 수동으로 승격했다. 중단부터 첫 쓰기 성공까지 12초가 걸렸다. |
| **보안** | 합성 개인정보 요청 330건 중 감사 원장에 남은 검출은 78건이다. 나머지 252건은 인증에서 거부된 것으로 추정했다. 예약된 키 교체 시각에서 3초가 지난 뒤 집계한 구 키 요청 990건은 모두 거부됐다. 첫 차단까지의 시간은 미측정이다. |

#### 두 실험 환경의 차이
| 구분 | v1 4-VM 아카이브 (`evidence/4vm_baseline_archive/`) | v2 5-VM HA 최종 제출 기준 (`evidence/` 루트) |
|---|---|---|
| **실측 기준** | 2026-12-08 · 4대 환경 | 2026-12-09 · 5대 환경. 당시 이미지의 OCI 라벨은 `508118d`다. 배포 당시 작업 폴더의 미커밋 변경까지 라벨로 식별할 수 없어 제출 소스와의 바이트 일치 여부는 미확인이다. |
| **VM 구성 · 쿼터 · NAT** | 4대 (`Small×3 + Medium×1 = 5C/10G/80G`) · NAT `10.0.1.95` | **5대 (`Medium×3 + Small×2 = 8C/16G/100G`) · NAT `10.0.1.105`** |
| **DB 고가용성** | `data-core-1` 단일 PG16 + `pg_dump` 복원 | **`data-core-1` Primary → `data-core-2` 비동기(`async`) Hot Standby WAL 복제 + `pg_promote` 무재기동 `12s` 쓰기 복구** |
| **월 고정비 (상용 환산)** | `$128 / 월` (손익분기 `3.23%`, 35% HIT 순절감 `40.2%`) | **`$202 / 월` (손익분기 `5.10%`, 35% HIT 순절감 `38.3%`)** |
| **고유 보존/신규 증빙** | 삭제 완료 후 생성부터 서비스 준비까지 **`506s`** 원본 보존 | `plan=0` 멱등성 · `2×2` 요인 실험 · Open-Model · CPU 스로틀링 · S1 Before/After 동시 드릴 · S4 클린(시험 중 소수점 오탐 미관찰 · `pending→firing`) · PG16 `12s` 페일오버 |

| 평가 영역 | 배점 | 본 보고서 장 | 핵심 근거 및 증빙 |
|---|---:|---|---|
| ① 기획·요구사항 | 8 | 1장 | 직원과 운영팀의 요구, 월 110만 건의 산출 근거와 기능별 목표 |
| ② 인프라 설계 | 20 | 2장 | 사용자와 관리자의 접속 경로, 부서별 캐시 격리, 서버별 자원 사용률, 구성 대안 |
| ③ 구축·재현성 | 12 | 3장 | Terraform과 Docker 구성, 서비스 기동 확인, 5대 환경의 변경 내역과 4대 환경의 재구축 시간 |
| ④ 검증·수치 | 15 | 4장 | 부하·병목·장애 시험, 백업 복원과 쓰기 복구 시간, 단기 오류율과 30일 가용성 목표 |
| ⑤ 보안·DevSecOps | 10 | 5장 | 접근 권한과 네트워크 통제, 정적 분석 지적과 조치, 정책 검사, 자동 빌드 |
| ⑥ AI 활용 | 8 | 6장 | 사전 설계와 역할 분담, 제안 오류를 확인하고 고친 15개 사례 |
| ⑦ 창의·상용화 | 7 | 7장 | 월 총비용과 직원별 비용, 규모가 10배로 커질 때의 대안과 식품 구매 업무 적용 예시 |
| ⑧ 시나리오 대응 | 20 | 8장 | S1 서버·모델 장애와 DB 승격, S4 키 유출 대응. 목표와 결과, 장애 원인, 개선 전후 비교는 `scenarios/`의 두 기록에 정리했다. |
| 공개 저장소 가산점 | +2 | 부록 | `Suya020504/modelport-lite`의 소스, 자동 검사 기록과 재현 절차 |

---

## 1. 기획 · 요구사항 (배점 8점)

### 1.1 문제 정의와 프로젝트 목표
부서별로 AI를 도입한 회사에서 직원이 고객 상담 내용을 요약하려는 상황을 가정했다. 직원은 필요한 답변을 받아야 하고, 운영팀은 다음 세 가지 질문에 답할 수 있어야 한다.

1. **보안** · 직원이 상담 기록에 포함된 연락처를 지우지 않고 보냈을 때 외부 모델로 전달되기 전에 막을 수 있는가?
2. **비용** · 한 부서가 같은 양식을 반복해서 요청하면 응답을 재사용할 수 있는가? 여러 요청이 동시에 들어올 때도 월 한도가 지켜지는가?
3. **가용성** · 주력 모델이나 서버에 장애가 생겼을 때 실제로 몇 건의 요청이 처리됐으며, 영향을 받은 구간을 추적할 수 있는가?

ModelPort Lite는 부서 키를 확인하고 민감정보를 검사한 뒤 캐시를 조회한다. 새로 처리할 요청은 부서 예산을 먼저 확보하고 모델에 보낸다. 주력 모델에 장애가 생기면 경량 모델로 한 번 더 시도한다. 운영자는 한 요청이 어디에서 끝났는지, 비용이 얼마나 발생했는지를 같은 화면에서 확인한다.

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
| 업무 시간 평균과 피크 | 하루 50,000건 ÷ 28,800초 = 약 1.74 RPS | 8시간 근무를 가정했다. 50~150 RPS는 출근·마감·배치 요청을 고려한 스트레스 시험 목표다. 도착률 시험에서 설정한 최고 부하는 55건/초다. |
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

### 1.5 검증 범위와 남은 한계
- **입증하는 범위**: 합성 트래픽·모의 업스트림(`mock-frontier`, `mock-sllm`)·합성 단가표 환경에서의 PII 7종 패턴 차단율(소수점 오탐 0건), 20스레드 동시성 예산 불변식(`spent + reserved <= monthly_budget_usd`), Redis 캐시 vs 앱 수평 확장(`2×2` 통제 실험) 개별 기여도, Open-Model(`dropped=0`) 및 cgroup v2 CPU 스로틀링, Edge/Upstream/Redis/PG16 Primary 4계층 장애 복구, `pg_dump` 백업·복원 RPO/RTO, Terraform IaC 멱등성·재현성 및 DevSecOps 5잡 자동 게이트.
- **운영 시 남는 위험**:
  1. **Redis 7 단일 노드(`data-core-1`)**: 8 vCPU 쿼터 한도 내 단일 배치이며, 장애 시 5초 서킷브레이커로 `Cache: BYPASS`(`HTTP 200`) 무중단 우회한다.
  2. **`model-ops-1` 단일 관측·모의 호스트**: 실험용 Mock LLM·Prometheus·Grafana 호스트로 단일 운영된다.
  3. **PostgreSQL 비동기 복제(`async`) + 수동 `pg_promote()`**: 본 실측에서는 `replay_lag_bytes=0` 상태에서 `5/5` 사전 카나리 무손실(`acknowledged_writes_lost_in_trial = 0`)을 확인했으나, 네트워크 단절·디스크 급사 시 미전송 WAL 손실 가능성을 완전히 배제할 수 없다.
  4. **30일 가용성 SLO 미측정 & Alertmanager 미배치**: 단기 부하 시험(`110s` `0/3,556`건)과 30일 누적 SLO `99.5%`(미측정)는 엄격히 분리하며, 경보 검증 범위는 Prometheus `PENDING→FIRING` 및 Grafana 시각화까지이다.
  5. **정규식 PII 경계 & 실제 유료 LLM 비범위**: 비정형 자연어 문맥 기밀·Base64 인코딩은 상용 Stage 2.5 NER/DLP 확장 대상이며, 보고서 FinOps·부하 수치는 합성 단가표·모의 업스트림 기준 실증이다.

### 1.6 핵심 기능 요구사항 (FR-01 ~ FR-08)
| ID | 기능명 | 핵심 수락 기준 | 구현 파일 및 자동 검증 |
|---|---|---|---|
| **FR-01** | 부서 API 키 인증 | `X-API-Key` / `Authorization: Bearer` SHA-256 해시 대조(평문 키 DB 미저장), 본문 파싱 전 무효/폐기 키 `401` 반환 | `app/gateway/main.py`, `test_auth_runs_before_body_validation` |
| **FR-02** | 선행·양방향 PII 가드레일 | 길이 상한 선검사(ReDoS 방지) 후 캐시 조회보다 먼저 실행. NFKC/Zero-width/유니코드 하이픈 정규화 + 주민번호·전화(`+82` 포함)·이메일·**Luhn 15/16자리 카드(소수점 배제)**·더미키 `422` 차단(원문 저장 0건) + 업스트림 응답 `redact_pii()` 출력 마스킹 | `app/gateway/pii.py`, `test_pii.py`, `test_redteam_hardening.py` |
| **FR-03** | 부서 격리 Redis 캐시 | `mp:v1:{dept}:{model}:{policy_ver}:{sha256}` TTL 600s(`maxmemory 256mb`), 적중 시 `$0`·`X-ModelPort-Cache: HIT`, 타 부서 `MISS` 격리, 장애 시 5초 서킷브레이커 `BYPASS`(로컬 시험은 4.1절 참조) | `app/gateway/cache.py`, `test_cache.py`, `w05_cache_miss_vs_hit.log` |
| **FR-04** | 동시성 안전 예산 제어 | `SELECT ... FOR UPDATE` + DB `CHECK(spent + reserved <= monthly_budget_usd)` + UTC 월 롤오버 + `budget_reservations` TTL 회수 + 원자적 `Idempotency-Key` (`409`/`422`) + 80% Soft-Cap `sllm` 다운그레이드 + **`psycopg 3` `target_session_attrs=read-write` 다중 호스트 Primary 자동 탐색**, DB 장애 시 Fail-Closed(`503`) | `app/gateway/store.py`, `sql/init.sql`, `tests/integration/test_postgres_concurrency.py`, `pg_replication_failover.log` |
| **FR-05** | 모의·실 AI 호출·SSE·자동 폴백 | OpenAI `messages[]`/`prompt` + 보안 우선 SSE 스트리밍(`stream=true`) 지원, `frontier` 장애 시 `sllm` 1회 자동 폴백(`fallback=true`, 캐시 미저장), 양쪽 실패 시 예약금 해제 후 `502` | `app/gateway/upstream.py`, `app/gateway/main.py`, `test_agent_and_usage.py` |
| **FR-06** | 관리자 운영·키 교체·HITL | `X-Admin-Key` 보호: `/admin/summary`, `/admin/keys/{dept}/rotate`(즉시 폐기 + 선택적 `grace_seconds`), `/admin/reap-reservations`, `/admin/upstream-fault`, `/admin/agent/diagnose`·`/decide` (`PydanticAI` HITL) | `app/gateway/main.py`, `app/gateway/agent.py`, `test_agent_and_usage.py` |
| **FR-07** | 운영 콘솔 & AX 포털 | 해시 기반 CSP 단일 HTML 콘솔(`GET /`): **`/readyz` 실제 `backends` 배지 자동 표기**, **HTTP 422 `error.type`별 분리**(`pii_detected` vs `idempotency_payload_mismatch` vs unknown), `s4_db_zero_raw_prompt.log` 감사 근거 연결 + Grafana 5섹션 29패널 AX 포털 | `console.html`, `modelport-ax-portal.json`, `test_redteam_hardening.py` |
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
  사용자 요청 경로(`HTTPS :443` → Nginx TLS 종료 → FastAPI 5단계 처리 과정 → Redis/PG16/Upstream)와 관리자 VPN 경로(`SSH :2201~2205`, `Grafana :3000`)를 아키텍처 도식과 방화벽 양쪽에서 분리했다. `model-ops-1`에서 내부 VIP(`https://192.168.10.100`)로 `curl -w` 5회 반복 실측한 결과, TCP/TLS 핸드셰이크(`~8~9.5ms`)와 업스트림 추론 대기(`TTFB 381~469ms`)가 명확히 분해되었다.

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
| `data-core-2` *(Standby)* | `1C / 2G` | **`19.80%`** | `21.19%` | **`14.76%`** | `15.40%` | `postgres-standby 23.9MiB / 768MiB`  |
| `model-ops-1` | `2C / 4G` | **`12.92%`** | `20.50%` | `0.64%` | `22.17%` | `mock-frontier 48.5MiB` · `grafana 46.3MiB` · `prom 42.6MiB` |

> 주 DB와 대기 DB의 3분간 디스크 사용률 최댓값은 각각 14.82%, 14.76%였다. 복제는 별도 DB 로그에서 `streaming`과 측정 시점의 `replay_lag_bytes=0`으로 확인했다. 같은 3분 동안 Edge별 요청 추정치는 4,087.5건과 1,847.5건이었다. 이 구간은 단일 앱 시험과 두 앱 시험이 섞여 있어 전체 합계로 분산 비율을 판정하기 어렵다.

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

### 2.3 요청을 처리하는 5단계와 부서별 캐시 검증
![ModelPort Lite 5단계 처리 과정 파이프라인](diagrams/pipeline-5step.svg)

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

### 3.1 Terraform으로 구축한 가상머신 5대와 Docker 빌드 시간
가상머신, 네트워크, 방화벽, 포트 포워딩, 송신 정책과 초기화 절차를 Terraform 코드로 관리했다.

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

- **W09·W10 배포 및 멀티스테이지 Docker 실측 (`evidence/docker_multistage_metrics.log`, `2026-12-09 13:03:19Z`)**:
  - **OpenSSH First-Match-Wins (`00-modelport-hardening.conf`)**: 사전순 최우선 파일로 `50-cloud-init.conf`보다 먼저 매칭되며, 이번 5-VM 실배포 **5/5 VM 전원**에서 `sshd -T` 실측 완료(`evidence/vm_hardening_ufw_sshd.log`).
  - **Terraform State 잠금 트레이드오프 (W09)**: 1인 개인 과제이므로 로컬 State(`terraform.tfstate`)를 `.gitignore`/`.claude/settings.json`/`package_submission.ps1`으로 보호하고, 팀/상용 환경에서는 동시 `apply` 충돌 방지를 위해 원격 백엔드(S3+Lockfile/DynamoDB 또는 `pg`) 전환이 필수임을 명시한다.
  - **W10 멀티스테이지 레이어 캐시 & 비루트 공급망 실측 (`edge-app-1` & `model-ops-1` 직접 계측)**:

| 이미지 (`docker-compose.*.yml`) | 크기 (`docker images`) | Cold `--no-cache` 빌드 | 소스만 변경 시 Cached 재빌드 | 실행 UID (`id`) | OCI 커밋 라벨 | `pip`/`setuptools` 잔존 |
|---|---:|---:|---:|---|---|:-:|
| `modelport/gateway:1.0.0` | **`413 MB`** | `87s` | **`8s` (`-90.8%` 단축)** | `uid=10001 gid=10001` | `508118d` *(실측 당시 HEAD)* | **`0` (완전 제거)** |
| `modelport/mock-llm:1.0.0` | **`244 MB`** | *(공유 1회 선빌드)* | — | `uid=10001 gid=10001` | `508118d` *(실측 당시 HEAD)* | **`0` (완전 제거)** |

> *(※ `evidence/docker_multistage_metrics.log`의 `oci_revision=508118d`는 5-VM 실환경 빌드 시점의 Git `HEAD`이며, 최종 제출 커밋의 `org.opencontainers.image.revision=${{ github.sha }}` 일치 여부는 GitHub Actions CI 3번째 잡에서 매 푸시마다 자동 검증된다.)*

### 3.2 Solid Cloud의 5대 구성과 배포 기록
학생 계정 한도인 8 vCPU와 16 GiB 안에서 Medium 3대와 Small 2대를 사용했다. 마지막 적용 로그에는 기존 네트워크와 VM 4대를 확인하고 VM 1대와 네트워크 관련 자원 5개를 추가한 기록이 있다. 총 11개 자원을 관리했고, 5대의 초기화와 방화벽은 별도 로그에서 확인했다. 근거는 `evidence/terraform_apply.log`와 `evidence/vm_hardening_ufw_sshd.log`다.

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

- **대시보드 구성과 검증** · 동일한 질문을 보냈을 때 응답이 바뀌는 이유를 바로 확인하도록, 일상적인 요청과 관리자 분석을 두 화면으로 나눴다.
  - **AI 요청**에서 부서와 모델을 선택하고 질문을 보낸다. 결과 카드에서 응답, 개인정보 차단 여부와 모의 비용을 확인한다. 같은 질문을 두 번 보내면 첫 요청과 재사용한 응답을 비교할 수 있다. 예산 시험은 동시 요청 30건을 성공, 예산 초과, 기타 오류로 나누어 표시한다.
  - **운영 분석**은 부서별 사용량과 위험 신호의 근거를 제시한다. 운영 브리핑은 확정 지출과 미정산 예약을 구분한다. 문서 검색과 표준 질문 양식은 수업에서 다룬 운영 기록을 실제 요청에 연결한다. 원자재 가격 예시는 합성 자료다. 5대 환경의 부하 실험과 로컬 시연의 요청 이력은 따로 읽는다.
  - **오류 판정** · 422 응답은 서버의 오류 유형에 따라 개인정보 검출, 요청 식별자 충돌, 기타 검증 오류로 나눈다. 개인정보 검출 건수에는 첫 번째 유형만 더한다. 일반 인증 실패와 키 교체 후의 재검증도 구분한다. 실제 저장소와 캐시 종류는 `/readyz` 응답에 따라 표시한다.
  - 로컬 브라우저에서 양쪽 탭의 라이트·다크 테마를 검사했다. 브라우저 오류, CSP 위반, 외부 리소스 요청, 인라인 스타일 속성이 모두 0건이었다. 아래 캡처는 로컬 모의 모델과 임시 SQLite로 실행한 화면이다. 실습 환경에서 수집한 수치는 4장과 8장에 제시했다.

![로컬 시연 · 같은 질문을 두 번 보내 첫 요청과 재사용의 처리 시간과 모의 비용을 비교한 화면](../evidence/console_paper_report.png)

![로컬 시연 · 개인정보를 포함한 요청을 차단하고 동시 요청 30건의 예산 판정을 표시한 화면](../evidence/console_graphite_live.png)

![운영 분석 화면 · 위험 알림과 근거 문서, 부서별 권장 질문 양식](../evidence/console_ops_insights.png)

### 3.4 W09 선언적 멱등성(`plan=0`) · 수평 확장(`2`) · 4대 재구축 시간 및 5대 정리 결과
W09 수업 기준에 따라 **선언적 멱등성(`No changes.`)**, **수평 확장 사전 계획(`count` 2→3)**, **전체 재구축 Cold RTO(삭제 완료 후 생성부터 서비스 준비까지)**, **최종 자원 정리(`expunge=true`)**를 버전별 로그로 구분했다.

| 버전 · 항목 | 실행 명령 | 실측 결과 | 원본 증빙 로그 |
|---|---|---|---|
| **v2 5-VM 선언적 멱등성** | `terraform plan -detailed-exitcode` | **`detailed_exitcode=0` (`No changes. Your infrastructure matches the configuration.`)** | `evidence/terraform_plan_nochange.log` |
| **v2 5-VM 수평 확장 프리뷰** | `terraform plan -detailed-exitcode` (`edge_app` 2→3, 미적용) | **`exit 2`** · 추가 5, 변경 0, 삭제 4 예정. 신규 Edge를 포함해 교체 대상 검토가 필요해 적용하지 않았다. | `evidence/terraform_scale_preview.log` |
| **v2 5대 자원 정리** | `terraform destroy` | 최종 로그에서 관리 자원 11개 삭제를 확인했다. | `evidence/terraform_destroy_5vm.log` |
| **v1 4대 재구축 기록** | 기존 자원 삭제 38초, 이후 생성 85초 + 초기화 대기 262초 + 배포 및 준비 확인 159초 | 삭제 완료부터 서비스 준비까지 **506초**. 삭제 38초를 합치면 **544초**다. 5대 전체를 같은 방법으로 잰 시간은 없다. | `evidence/4vm_baseline_archive/terraform_repro_rto.log` |

---

## 4. 검증 · 수치 (배점 15점)

### 4.1 게이트웨이 단위 테스트와 데이터베이스 동시성 검사
| 테스트 스위트 | 건수 | 핵심 검증 내용 | 실행 결과 |
|---|---:|---|---|
| `tests/unit/test_pii.py` | 18 | 합성 주민번호·전화·이메일·카드·`sk-`/`AKIA`/`mp_` 키 + 전각·Zero-width 우회 12종 `422` 및 정상 6종 오탐 0건 | **18 / 18 PASS** |
| `tests/unit/test_pipeline.py` | 24 | 정상 `200`, 캐시 `HIT $0`, 타 부서 `MISS` 격리, PII 원문 미저장, 20스레드 Barrier 예산 불변식, `frontier 503` 폴백, 양쪽 장애 `502` 해제, Redis `BYPASS`, 키 교체 `401→200`, DB Fail-Closed `503`, 엄격 CSP | **24 / 24 PASS** |
| `tests/unit/test_redteam_hardening.py` | 15 | Luhn(15/16자리)+소수점 배제, 혼합구분자·유니코드 하이픈·`+82`, 출력 PII 마스킹, 원자적 `Idempotency-Key`(`409`/`422`), 월 롤오버, TTL 회수 후 지연 정산, 80% Soft-Cap, `grace_seconds`, ReDoS, `/readyz` `backends`, `console.html` HTTP 422·401 분기 회귀 검증 | **15 / 15 PASS** |
| `tests/unit/test_mock_llm.py` / `test_cache.py` / `test_store.py` | 10 | 결정적 응답·`force_503` 토글(4), 부서 키 격리·닫힌 포트 Redis Fail-Fast 첫 실패 2초·재시도 50ms 미만(3), PG Fail-Closed·원문 컬럼 부재(3) | **10 / 10 PASS** |
| `tests/unit/test_agent_and_usage.py` | 8 | `PydanticAI` HITL 읽기·`requires_approval=True` 승인/거부·`UsageLimits`, `/v1/usage/me`, OpenAI→Claude 크로스벤더 폴백, GPT-6.2-sol `OpenAIResponsesModel`, OpenAI SSE `stream=true` | **8 / 8 PASS** |
| `tests/unit/test_seed_design_and_ops_hub.py` | **5** | **SEED Doctor 정적 CSS 토큰 감사(12색·7타이포·4반경·크림색 0건·인라인 `style` 0건)**, **운영 브리핑(`spent` vs `reserved`·고아 예약·부서 격리)**, **세컨드 브레인(출처 인용·PII `422` 차단)**, **통합 HITL 회수 거버넌스 루프**, **표준 워크플로우 추천(`403` 격리·핫패스 장애 격리)** | **5 / 5 PASS** |
| `tests/integration/test_postgres_concurrency.py` | 2 | **GitHub Actions 실 `postgres:16-alpine` + `modelport_app` 최소권한**: 20스레드 `FOR UPDATE` + `DELETE audit_logs` 거부 + 월 롤오버 + TTL 지연 정산 + 원자적 멱등성 + 유예 키 교체 | **2 / 2 PASS (CI PG16)** |
| **정적·컨테이너 공급망 사전 검증** | 6종 | Blocking `trivy config` · 멀티스테이지 빌드+OCI SHA+Blocking `trivy image --ignore-unfixed` · `promtool`(21규칙, 5테스트) · `nginx -t` · `pglast` · `OPA Conftest`(5-VM 6/6 + 위반 5/5) | **전 항목 PASS** |

### 4.2 SLI / SLO / SLA 구분, 관측 기준 분리 (W06 · W13) 및 경보 구조
- **SLI · SLO · SLA 및 단기 부하 시험 판정의 엄격한 분리 (W13)**:
  1. **k6 부하 시험 HTTP 실패 기준 (`http_req_failed`)**: 관측 위치 `model-ops-1 → https://192.168.10.100/v1/chat/completions`, 분모 = 해당 시험 시간창의 총 요청 수(110s 기준 `3,107` / `3,556`건), 분자 = 비-200 HTTP 응답 또는 TCP 연결 실패.
  2. **서비스 가용성 SLI (`config/prometheus/alerts.yml`)**: 관측 위치 = Prometheus `http_requests_total{path=~"/v1/.*"}`, 분모 = `/v1/*` 전체 요청, 분자 = **`5xx`(`502`/`503`)만 오류 산정**(`422` PII 차단과 `429` 예산 차단은 정상 정책 집행이므로 오류에서 제외).
  3. **30일 목표**는 요청 중 99.5% 이상이 5xx 없이 처리되는 것이다. 30일 누적 결과는 미측정이다. 허용 오류 비율은 요청의 0.5%이며, 이를 시간으로 환산한 216분은 트래픽이 균일하다고 가정한 참고치다.
  4. **SLA**: 외부 상용 계약 약속(본 실습 비범위; 사내 전환 시 SLO보다 완화된 `99.0%` 예시 적용).
- **W06 Prometheus Pull · `PENDING` → `FIRING` · Alertmanager 미배치 고지**:
  - `up{job="node"} == 1`(호스트 생존)과 `up{job="modelport-gateway"} == 0`(앱 장애)을 분리하고, 모든 경보는 `for:` 지속시간 동안 `PENDING`을 거쳐 `FIRING`으로 전이된다(S4 실측 `evidence/s4_alert_transitions.log` 및 CI `promtool` 단위 테스트 검증). **Alertmanager는 미배치 상태**이므로 검증 범위는 Prometheus `/alerts` `FIRING` 및 Grafana 시각화까지이며, 외부 통지(Slack/PagerDuty) 성공을 주장하지 않는다.

| SLI / SLO 지표 | 목표치 | PromQL 정의 (`config/prometheus/alerts.yml`) | 알림 등급 및 발화 조건 |
|---|---|---|---|
| **가용성 Fast Burn** | 30일 **99.5%** *(미측정)* | `modelport:sli_error_ratio:rate15m > (14.4 * 0.005)` AND `rate5m > 0.072` | **`page` (14.4×)**: `error > 7.2%`, `for: 1m` (`ModelPortAvailabilityBurnRateHigh`) |
| **가용성 Slow Burn** | 30일 **99.5%** *(미측정)* | `modelport:sli_error_ratio:rate6h > (6 * 0.005)` AND `rate30m > 0.030` | **`ticket` (6×)**: `error > 3.0%`, `for: 15m` (`ModelPortAvailabilityBurnRateSlow`) |
| **응답 지연 SLO** | **p95 <= 500ms** *(캐시 <= 100ms)* | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{path="/v1/chat/completions"}[5m])))` | `ticket`: `p95 > 0.5s`, `for: 3m` |
| **예산·가용성 보호** | DB 오류와 노드 중단 감지 | `up{job="modelport-gateway"} == 0` / `increase(modelport_db_errors_total{stage=~"auth\|reserve"}[5m]) > 0` | `page`: `for: 1m` (`ModelPortGatewayDown`, `ModelPortDBFailClosed`) |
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
| 실제 캐시 적중률 (`Cache: HIT`) | `0.00%` (`OFF`) | **`34.39%`** | 설정한 반복 비율 35% | *`33.67%`* |
| 요청당 평균 모의 비용 (`USD/req`) | `$0.000242739` | **`$0.000167498`** | **`-31.0%`** | *`$0.000170`* |

#### (B) W13 통제 `2×2` 요인 실험 — 앱 수평 확장(1→2대) vs Redis 캐시(OFF→ON) 기여도 분리
앱 수와 캐시 사용 여부를 조합해 네 조건을 한 번씩 측정했다. 모델은 frontier, 반복 질문 설정은 35%, 가상 사용자는 30명에서 60명으로 늘렸고 조건별로 75초씩 실행했다. 각 실행 전에 Redis를 초기화했다. 실험 로그에는 마케팅·개발·재무팀, 현재 재실행 스크립트에는 개발·재무팀이 적혀 있다. 당시 요청별 부서 구성과 순서는 확인할 수 없어 완전히 같은 부하에서의 인과효과로 단정하기 어렵다. 아래 표는 `evidence/w13_factorial_2x2.log`와 `evidence/k6_fac_*.json`을 바탕으로 반올림 전 수치로 계산했다.

| 실험 조건 (`75s`, 매 실행 전 `FLUSHDB`) | 총 요청 | `RPS` | `avg (ms)` | `p95 (ms)` | `p99 (ms)` | 시험 오류 | 캐시 적중 | 모의 단가 (`USD/req`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **① `1app_off`** (`1 App · 캐시 OFF`) | `2,615` | `34.40` | `409.36` | `467.10` | `512.93` | `0/2,615` | `0.00%` | `$0.000242` |
| **② `1app_on`** (`1 App · 캐시 ON` — **캐시 단독**) | **`2,911`** | **`38.39 (+11.6%)`** | **`288.30 (-29.6%)`** | `461.99 (-5.1ms)` | `511.57` | `0/2,911` | **`32.26%`** | **`$0.000170 (-29.8%)`** |
| **③ `2app_off`** (`2 Apps · 캐시 OFF` — **서버 증설 단독**) | `2,639` | `34.96 (+1.6%)` | `401.54 (-1.9%)` | **`459.07 (-8.0ms)`** | **`501.15 (-11.8ms)`** | `0/2,639` | `0.00%` | `$0.000242 (-0.2%)` |
| **④ `2app_on`** (`2 Apps · 캐시 ON` — **결합**) | **`2,926`** | **`38.70 (+12.5%)`** | **`282.84 (-30.9%)`** | **`451.94 (-15.2ms)`** | **`490.18 (-22.8ms)`** | `0/2,926` | **`31.61%`** | **`$0.000175 (-27.7%)`** |

> **무엇이 빨라졌나** · 앱이 한 대일 때 캐시를 켜면 평균 지연이 29.6%, 요청당 모의 비용이 29.8% 줄고 처리량이 11.6% 늘었다. 캐시 설정을 고정하고 앱을 두 대로 늘리면 p95는 캐시를 끈 경우 8.03ms, 켠 경우 10.05ms 줄었다. 각 조건을 한 번씩 측정했으므로 반복 시행에서 같은 차이가 날지는 확인이 필요하다.

#### (C) W13 Open-Model 도착률 시험 (`MODE=open`, `ramping-arrival-rate 15 → 35 → 55 req/s`)
Closed-Model(`ramping-vus`)의 응답시간-처리량 결합 한계를 보완하기 위해 단계별 도착률을 지정한 Open-Model 시험을 수행했다(`evidence/k6_open_model.json`, `95s`). 총 **`2,812`건** 처리(`평균 29.65 req/s`, **피크 `55 req/s`**), **`dropped_iterations = 0`**, 시험 오류 **`0.00% (0/2,812)`**, `avg 278.20ms`, **`p95 453.42ms` (`< 500ms` 통과)**, `p99 475.59ms`, 캐시 적중 `33.11%`로 55 RPS 피크에서도 요청 유실 없이 안정 처리함을 실증했다.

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
| **② 주 데이터베이스 중단** | Redis는 유지하고 `data-core-1`의 PostgreSQL만 중단 | 13:26:34 UTC에 중단하고 내부 VIP에서 HTTP 503 응답을 확인했다. |
| **③ Standby 승격** | `data-core-2`에서 `SELECT pg_promote(true, 60)` 실행 | `T1 = 13:26:38Z`, `pg_is_in_recovery=f`, **DB 승격 소요 `4초`** |
| **④ 쓰기 재개** | 게이트웨이를 재시작하지 않고 두 주소에서 쓰기 가능한 DB를 탐색 | 13:26:46 UTC에 내부 VIP에서 첫 쓰기 성공(12초). 이후 두 외부 경로도 각각 성공했다. 새 주 서버의 감사 행은 31093~31095다. |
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

### 6.2 AI 결과물 검증 절차 및 실제 AI 오류 포착·교정 사례 (총 15건)
AI가 제안한 구성은 과제 안내서와 수업 자료에 대조했다. 코드는 단위 시험과 CI로 검사하고, 가상머신 구성과 장애 결과는 12월 9일 시험 로그로 확인했다. 이후 수정한 콘솔은 로컬 브라우저에서 검증했다. 다음 표에는 문제를 발견한 근거와 수정 과정을 정리했다.

| # | 단계 | AI의 잘못된 제안/코드 | 포착 방법 | 교정 조치 및 검증 |
|---|---|---|---|---|
| **1** | 기획 심사 | D-7 지연 시 *"웹 콘솔로 VM 만들고 실패 원인만 적으라"* 제안 | 안내서 PDF 3·7쪽 원문 대조 | 즉시 폐기 → W09 공식 `cloudstack ~> 0.5.0` 100% IaC 고정 |
| **2** | 교차 리뷰 | `cloud-init.tftpl` `ufw port 80/tcp` 오문법 & `keepalived_script` 누락 | `keepalived.conf.tmpl` 대조 | `port 80 proto tcp` 교정 + 시스템 계정 생성 |
| **3** | 단위 테스트 | `redis-py 8.x` 기본 재시도로 Redis 다운 시 **7.6초 지연** | 닫힌 포트 실측 테스트 | `Retry(NoBackoff(), 0)` + 5s 서킷브레이커로 재시도 대기 제한 |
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
| **15** | 최종 검수 | 예산 시험에서 인증·통신 오류도 한도 초과로 집계. 3초를 제외한 키 시험을 1초 이내 차단으로 해석 | 오류별 화면과 k6 스크립트 대조 | 응답 원인별 집계, 최초 차단 시간 미측정 표시, 반올림 전 비용 재계산 |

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

- 월 고정비 202달러를 캐시만으로 회수하려면 기준 비용 3,960달러의 약 5.10%를 절감해야 한다. 사용자가 5,000명이고 캐시 적중률이 35%, 남은 토큰 중 경량 모델 전환 비율이 15%라면 월 1,518.62달러, 연간 약 18,223달러를 절감할 것으로 추정한다.

### 7.2 10배 상용 확장 로드맵 (5,000명 → 50,000명 · 월 1,100만 건) 및 잔여 한계 해소
| 예상 병목 / 잔여 한계 | 현재 5-VM HA 구조의 한계 | 10배 확장(5만 명) 상용 해법 | 기대 효과 |
|---|---|---|---|
| **1. PG16 비동기 복제·수동 승격 & 행 잠금** | `async` WAL 복제 + 수동 `pg_promote()` + 부서 행 `FOR UPDATE` 직렬화 | **Patroni + etcd 자동 승격 HA** + **하이브리드 원장(Redis Cluster 버킷 + PG 배치 정산)** | 무인 DB 페일오버 `RTO <= 30s`, 쓰기 10배 확장 |
| **2. Redis 7 단일 노드 포화** | `data-core-1` 단일 인스턴스(`256MB`, 장애 시 `BYPASS`) | **Redis Sentinel / Cluster (3샤드)** + 부서별 LRU 쿼터 분리 | 캐시 가용성 99.95%, 대용량 워킹셋 유지 |
| **3. Keepalived 선점형 VRRP & 정적 2 Edge** | 동시 장애 중 연결 초기화 15건과 시간 초과 9건 · 외부 `443` 단일 PF | 단기: Keepalived **`nopreempt`** / 상용: **매니지드 ALB/NLB + K8s HPA** | 전환 시 연결 실패 감소 기대 |
| **4. 정규식 PII 경계 & `model-ops-1` 단일** | 구조화 PII 중심 · Alertmanager 미배치 · 단일 Ops 호스트 | **Stage 2.5 한국어 NER/DLP(Presidio/KoNER)** + **Alertmanager(Slack/PagerDuty) + 관측 이중화** | 문맥 기밀 커버리지 확대 + E2E 알림 자동화 |
| **5. 자체서명 TLS & 내부 평문 구간** | 내부 `:8000/:5432/:6379` 비TLS · 정적 `.env` | **사내 CA/ACME + HSTS**, **PG `sslmode=verify-full` + mTLS**, **Vault/KMS 동적 시크릿** | 내부 구간 암호화와 접근 이력 관리 강화 |

### 7.3 식품 구매팀이 원재료 시황을 요약한다면
구매팀이 매일 아침 코코아와 원유 가격 변동을 요약하는 상황을 가정했다. 같은 시황 보고서를 여러 사람이 요청하면 추론 비용이 반복해서 발생한다. 이때 거래처별 계약 단가가 질문에 섞이면 외부 전송 위험도 생긴다. 그래서 예측값을 계산하는 일과 설명을 작성하는 일을 분리하고, 게이트웨이는 질문의 전달 범위와 비용을 관리하도록 설계했다.

![정량 예측(Custom ML) 읽기 전용 뷰와 전사 AI 어시스턴트 거버넌스 2계층 레퍼런스 구조도](diagrams/cpg-mlops-llm-governance.svg)

| 수업 원리 | 구매 업무에 적용할 설계 | 게이트웨이에서 구현한 기능 | 검증 범위 |
|---|---|---|---|
| W01·W07 망 분리와 최소 권한 | 거래처별 원가는 사내에 두고 요약한 값만 읽도록 권한을 제한한다. | 부서 인증 후 개인정보 패턴을 검사한다. | 정규식으로 계약 단가 같은 업무 기밀을 모두 식별할 수는 없다. |
| W05·W13 캐시와 지표 | 기준일과 자료 버전을 질문에 넣어 새로운 시황과 이전 시황을 구분한다. | 부서와 모델별로 같은 질문의 답변을 재사용한다. | 개발팀에서 두 번째 요청은 26.88ms였다. 재무팀은 같은 문장으로 새 답변을 받았다. |
| W04·W14 장애 대응 | 시황 갱신이 늦어지면 이전 기준일을 표시하고 담당자가 게시를 결정한다. | 주력 모델 장애 때 경량 모델로 전환한다. 운영 도구의 변경 작업에는 승인 절차가 있다. | 모델 장애 시 대체 응답을 시험했다. 구매 결정이나 ERP 갱신은 시험하지 않았다. |

원자재 차트의 가격과 예측 오차는 합성 예시다. Solid Cloud에서 측정한 범위는 오른쪽의 게이트웨이와 공유 원장이다. 왼쪽의 ERP 연동, 예측 모델 학습과 읽기 전용 데이터 뷰는 확장 설계다. `docs/ADR.md`의 ADR-007에 설계 근거를 기록했다.

---

## 8. 시나리오 대응 · 서비스 장애와 키 유출 (배점 20점)

두 상황에서 판단 기준을 다르게 잡았다. S1에서는 사용자가 끝까지 답변을 받았는지 확인했다. S4에서는 유출된 키가 더 이상 통하지 않는지, 경보가 언제 울렸는지 각각 확인했다. 시간대별 기록과 후속 조치는 `scenarios/S1_failover_postmortem.md`와 `scenarios/S4_security_postmortem.md`에 담았다.

![S1의 장애 대응과 S4의 키 교체 절차 · 경보 발령과 예약 교체는 별도 측정](diagrams/scenario-response.svg)

### 8.1 S1 · 서버와 모델이 함께 멈췄을 때
- **실측 개요 (`2026-12-09 13:21:14 ~ 13:26:48 UTC`, ※ 외부 NAT `:443/:8443`은 정적 포워딩 제약이 있어 VIP 전환은 내부망 `192.168.10.100` 기준 실측, 동시 장애는 Edge+업스트림 2종이며 Redis·PG16은 독립 분리 드릴)**:
  1. **S1a 개선 전 대조군 (`evidence/s1_before_single_edge.log`)**: 단일 Edge 직접 경로(`https://192.168.10.10/healthz`)에서 `edge-app-1` 전체 중단 → `13:21:20Z~39Z` **19/28회 연속 `HTTP 000` (`20초` 전면 중단)**.
  2. **S1b 개선 후 동시 2중 장애 (`evidence/s1_curl_probe.log`, `s1_simultaneous_drill.log`, `s1_simultaneous_k6.json`)**: `20 VU` 실시간 채팅 부하(`905`건)가 흐르는 **동시에** `edge-app-1` 전체 스택 중단 + `mock-frontier force_503=true` 주입.
     - 내부 VIP `/healthz` 1초 프로브: **`55/55 HTTP 200` (실패 0건)**, `ip -4 addr` VIP 소유권 `edge-app-1 → edge-app-2 → edge-app-1` 전환 확인.
     - 20명이 동시에 이용하는 조건에서 채팅 905건 중 881건이 성공했다. **성공률 97.35%로 사전 목표 99%에 미달**했다. 연결 초기화 15건과 시간 초과 9건은 앱의 HTTP 5xx 집계에 나타나지 않는다. k6의 오류율과 요청 검사 기준은 실패했다. 대체 모델은 396건을 처리했다. 성공 응답의 p95는 434.03ms로 500ms 기준을 충족했고, 전체 요청의 p95는 438.55ms였다. 상태 확인 요청은 실패가 없어 정확한 VIP 전환 소요 시간을 계산할 수 없었다.
  3. **캐시와 DB를 각각 중단한 시험** · Redis가 멈췄을 때 캐시를 우회해 HTTP 200을 반환했다. 주 DB 중단 때는 HTTP 503을 관측했다. 대기 서버를 수동으로 승격하는 데 4초, 내부 VIP에서 쓰기가 처음 성공하기까지 총 12초가 걸렸다.

| S1 개선 전후 비교 | 개선 전 (단일 Edge · 단일 DB · 폴백 없음) | 개선 후 (5-VM HA 실측) | 검증 근거 |
|---|---:|---:|---|
| Edge 중단 시 `/healthz` 가용성 | **`19/28 HTTP 000` (`20초` 전면 중단)** | **`55/55 HTTP 200` (실패 0건)** | `s1_before_single_edge.log` vs `s1_curl_probe.log` |
| 동시 20-VU 채팅 + Edge 중단 + `frontier 503` | *미실측 (단일 Edge `/healthz` 20s 전면 `HTTP 000` 실측 기반 설계 대조; 폴백 미구현 시 `502`)* | **`881/905 (97.35%) HTTP 200`**, **`0 5xx`**, **`396`건 `sllm` 폴백**, 성공 `p95 434.03ms` (전체 `438.55ms`, k6 `failed/checks FAIL`) | `s1_simultaneous_drill.log` · `s1_simultaneous_k6.json` |
| Redis 중단 시 응답 · 지연 | 로컬 기본 재시도 **`~7.6s`** | **`HTTP/2 200` (`Cache: BYPASS`)**, 로컬 단위 시험에서 최초 연결 실패 2초 미만, 차단기 작동 중 50ms 미만 | `s1_simultaneous_drill.log` · `test_cache.py` |
| PG16 주 서버 장애 | 백업 복원에 의존 | HTTP 503 확인 후 수동 승격 완료까지 4초, 첫 VIP 쓰기 성공까지 12초. 사전 확인용 데이터 5건을 모두 조회했다. | `evidence/pg_replication_failover.log` |
| W14 백업·복원 무결성 | 수동 복원 | `31,059`행 **`RPO 3s / RTO 2s`** · 5/5 테이블 SHA-256 `OK` · 변조 **`exit 2`** | `evidence/s1_backup_restore.log` |

![5-VM HA Grafana AX 포털 — S1 장애 내성(frontier 503 폴백 · Redis BYPASS · 5-VM CPU/RAM/Disk I/O 실시간 관측)](../evidence/grafana_ax_portal_infra.png)

### 8.2 S4 · 키 유출 대응과 개인정보 차단
- **실측 개요 (`2026-12-09 13:23:35 ~ 13:25:52 UTC`)**: Luhn + `(?<![\d.])` 소수점 배제 및 영숫자 페이로드 교정을 완료한 `s4_attack.js` (`DURATION=85s`, `ROTATE_AT=20s`, 총 `1,677` 요청)를 5-VM 실환경에서 재실행하고 Prometheus `/api/v1/alerts`를 3초 주기로 폴링했다.
  - **k6 전 항목 100.00% 통과**: **`1,821 / 1,821` checks PASS (`0 failed`)** — `s4_pii_blocked=330`, `s4_pii_not_blocked=0`, `s4_leaked_key_ok_before_rotation=145`, **`s4_revoked_key_rejected=990`**, **`s4_revoked_key_accepted=0`**, `s4_guess_accepted=0`.
  - **차단 근거** · 감사 테이블에는 API 키 24건, 주민번호·전화·이메일 각 14건, 카드 12건이 기록됐다. 합계 78건을 전체 330건에서 뺀 252건은 스크립트의 허용 조건을 바탕으로 인증 거부로 추정했다. 감사 테이블에는 원문 열이 없다. Redis에서는 키 10개를 표본으로 확인하고 저장된 값에서 합성 패턴 4개를 검색했다. 일치는 0건이었다. 교체 예정 시각 후 3초는 구 키 거부율 집계에서 제외했다.
  - **경보와 조치 시점** · 13:23:35 UTC 첫 관측에서 18초 뒤 두 경보가 대기 상태가 됐고, 78초 뒤 발령됐다. 탐지 목표 3분 이내에 들었다. 키 교체는 미리 예약한 작업으로 시험 20초에 실행됐다. 경보를 보고 사람이 조치할 때 걸리는 시간과 외부 알림 전달은 미측정이다.

| S4 보안 통제 항목 | 개선 전 (기본 / v1 1차 오탐) | 개선 후 (5-VM 클린 실측 + CI 5잡) | 검증 근거 |
|---|---|---|---|
| 합성 개인정보 요청 | 4대 시험에서 카드로 분류한 140건에 오탐 포함 | 330건 중 내용 검사에서 78건 차단, 인증 거부 252건 추정. Redis 값에서 지정한 4개 패턴 일치 0건 | `s4_attack_output.log` · `s4_db_zero_raw_prompt.log` |
| 예약 로테이션 후 유출 키 차단 | 수동 교체·재기동 | **교체 예정 시각 3초 후부터 구 키 990건 모두 401. 최초 차단 지연 미측정** | `evidence/s4_attack_output.log` |
| W06 경보 `PENDING → FIRING` | 탐지 불가 | **`13:23:35Z inactive → 13:23:53Z pending → 13:24:53Z firing`** 실측 | `evidence/s4_alert_transitions.log` |
| 5/5 VM SSH/UFW · Egress · OPA | `99-` SSH · `protocol=all` | **5/5 VM `00-` SSH + VPN `ufw` 실측**, **TCP 25 `BLOCKED_OK`**, **OPA `R1~R5` 5/5 차단** | `vm_hardening_ufw_sshd.log` · `s4_db_zero_raw_prompt.log` |
| 감사 원장 위변조 방지 | 일반 계정(`DELETE` 가능) | **`modelport_app` append-only (`INSERT/SELECT` 전용 — 실 PG16 CI `DELETE` 거부 실증)** | `sql/02-app-role.sh` · PG16 CI |

![5-VM HA Grafana AX 포털 — FinOps 부서별 예산·캐시 적중 및 S4 보안 가드레일(PII 5종 차단 · 401 급증) 실측 캡처](../evidence/grafana_ax_portal_security.png)

> **관측 해석** · Grafana의 429 패널은 해당 구간에 시계열이 없어 `No data`로 표시됐다. 이 화면만으로 발생 건수를 알 수 없어 시험별 429 건수는 k6 로그와 함께 확인했다.

### 8.3 회고

처음에는 서버 상태 점검만으로 장애 대응을 설명하기 쉬웠다. 그러나 점검 요청 55회가 성공한 동안 채팅 24건이 실패했다. 다음 시험에서는 전환 전후의 요청을 같은 식별자로 추적하고, 재시도한 요청이 두 번 청구되지 않는지도 함께 확인해야 한다. 키 교체 시험에서도 예약한 조치와 경보 발령 사이의 시간을 분리해 기록해야 운영자가 대응한 시간을 제대로 평가할 수 있다.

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
| **W07** | 최소 권한, 전송 암호화, 비밀정보 관리 | 관리자·부서 권한과 방화벽 규칙 분리, TLS 종료 구간 명시 | `vm_hardening_ufw_sshd.log`, `02-app-role.sh` |
| **W08** | 진로 특강 · 포트폴리오 구성 | README에 구성도, 선택 이유, 장애 수정 내역, 로컬 재현 절차를 연결했다. | `README.md`, `docs/ADR.md` |
| **W09** | Terraform 선언적 IaC, `count` 확장, `plan=0` 멱등성, `expunge=true`, State | 기존 자원 5개 확인·6개 추가, `plan -detailed-exitcode 0`, `edge_app 2→3` `exit 2`, `destroy` 11개 삭제, v1 `506s` Cold RTO 보존 | `terraform_plan_nochange.log`, `terraform_scale_preview.log`, `terraform_destroy_5vm.log` |
| **W10** | 멀티스테이지 빌드, 레이어 캐시, 비루트 UID, 불변 커밋 태그, 볼륨 보존 | `cold 87s → cached 8s (-90.8%)`, `413MB`, `uid=10001`, `oci_revision=508118d`, `pip/setuptools=0`, Blocking `trivy image` | `evidence/docker_multistage_metrics.log`, `.github/workflows/ci.yml` |
| **W11·W12** | 프로브 구분, `ConfigMap`/`Secret`(base64≠암호화), 자원 상한·CPU 스로틀링, K8s 비교 | `/healthz` vs `/readyz`, 5 Compose 자원 상한, **cgroup v2 `0.25 vs 1.00 CPU` `4.83× RPS` 실측**, K8s 미배포 개념 대응표 | `evidence/w13_cpu_throttling.log`, `docker-compose*.yml`, `REPORT.md` §2.4 |
| **W13** | SLI/SLO/SLA, 30일 SLO 분리, Fast+Slow Burn, 통제 부하 실험(Closed/Open) | 110s `0/3,556` vs 30일 `99.5%` 미측정 분리, **`2×2` 통제 실험**, **Open-Model `dropped=0`**, Fast `14.4×`/Slow `6×` | `w13_factorial_2x2.log`, `k6_open_model.json`, `config/prometheus/alerts.yml` |
| **W14** | RPO/RTO 정량 검증, 백업 무결성(`exit 2`), DB 페일오버, AIOps 승인 분리, 7섹션 포스트모템 | `31,059`행 `RPO 3s / RTO 2s`·변조 `exit 2`, **PG16 `4s` 승격·`12s` 무재기동 쓰기 RTO(`5/5` 카나리)**, `.claude/settings.json` + `PydanticAI` HITL, S1·S4 포스트모템 | `s1_backup_restore.log`, `pg_replication_failover.log`, `agent.py`, `scenarios/S1·S4` |
| **W15** | 주차 게시 자료 확인 | 12월 7일 LMS 확인 기준 추가 강의 영상·첨부 자료 없음 확인 완료 | 수업 인계 문서 확인 완료 |

### A.1 Public GitHub 저장소 및 제출물 구조
- **Public GitHub URL**: `https://github.com/Suya020504/modelport-lite` (`main` 브랜치, Gitleaks 0 leaks, CI 5/5 GREEN)
- **제출 파일** · 학번 폴더에 소스, 보고서, 시연 영상과 증빙을 넣었다. 패키징 시 금지 파일명과 텍스트 내 비밀정보 패턴을 검사한다.
  - `docs/REPORT.md`, `docs/REPORT.pdf` (같은 원고에서 생성), `docs/demo.mp4`, `README.md`, `DESIGN.md`, `SPEC.md`, `CLAUDE.md`, `AGENTS.md`, `ai-log.md`, `THIRD_PARTY.md`, `docs/ADR.md`, `docs/INTERVIEW_FAQ.md`
  - `.claude/settings.json`, `.github/workflows/ci.yml`, `terraform/` (`tfvars`/`tfstate` 제외), `policy/`, `app/`, `config/`, `docker-compose*.yml` (`data-standby.yml` 포함), `scripts/`, `tests/`, `docs/`, `scenarios/`, `evidence/` (5-VM·SEED 감사 실측 43종 + `4vm_baseline_archive/` 12종)

### A.2 제3자(조교/평가자) 재현 실행 순서
```bash
# 1. 저장소 루트 또는 압축을 푼 학번 폴더에서 실행한다. Python 3.12~3.13 기준. 종료할 때 Ctrl+C를 누른다.
python -m pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python -m pytest -v
python scripts/run_live_local.py --demo
# 선택 검사. Python Playwright와 Chrome이 설치된 환경에서 실행한다.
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
# 생성·변경·삭제 목록과 사용 한도를 직접 검토한 뒤에만 적용한다.
terraform apply tf.plan

# 4. 전용 실습 환경에서만 실행한다. 전체 실험은 장애 주입과 DB 승격을 포함한다.
# 두 번째 실험은 Redis 데이터를 초기화한다. 사전에 시험 환경과 데이터 범위를 확인한다.
cd ..
./scripts/run_solidcloud_all.sh ~/.ssh/modelport_ed25519
./scripts/run_solidcloud_factorial.sh ~/.ssh/modelport_ed25519

# 5. PDF 생성. ZIP 재생성은 Git으로 복제한 저장소에서만 실행한다.
python scripts/build_report_pdf.py
# Windows PowerShell에서 본인의 학번과 이름을 입력하고 새 출력 폴더를 지정한다.
$studentId = Read-Host "학번"
$studentName = Read-Host "이름"
powershell -ExecutionPolicy Bypass -File scripts/package_submission.ps1 -StudentId $studentId -StudentName $studentName -FolderMode student_name -OutputDirectory ./dist/final
```

### A.3 참고 자료 및 오픈소스 출처
- 단국대학교 2026-2 「인프라 설계 및 구축」 과제 안내서 및 W01~W14 공식 실습 교안·강의 전사본
- Solid Cloud CloudStack Provider 참조 패턴: `https://github.com/dku-infra-course/lab1`
- 전체 사용 패키지·컨테이너 이미지·도구 버전 및 라이선스 상세 목록: `THIRD_PARTY.md`
