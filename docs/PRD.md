# Suya AI Desk 요구사항과 검증 범위

직원의 AI 요청을 부서별로 처리하고, 개인정보와 예산을 확인하는 게이트웨이입니다.

| 항목 | 내용 |
|---|---|
| **문서 성격** | 제품·인프라 통합 요구사항 정의서 (Product & Infrastructure Requirements Document) |
| **대상 과목** | 단국대학교 2026학년도 2학기 「인프라 설계 및 구축」 최종 과제 (개인 과제) |
| 공개 저장소 | [Suya020504/modelport-lite](https://github.com/Suya020504/modelport-lite) |
| **실행 환경** | Solid Cloud 2.0 (Apache CloudStack, Zone `DKU`, 계정 가용 쿼터 `8 vCPU / 16 GiB`) |
| **최종 배치 (v2)** | **5-VM HA 3계층** (`Medium × 3 + Small × 2 = 8 vCPU / 16 GiB / 100 GiB`, Edge 2대 + PG16 Primary/Async Standby 2대 + Ops 1대), Docker Compose (`network_mode: host`) *(※ 직전 v1 4-VM `5C/10G` 기준선은 `evidence/4vm_baseline_archive/` 보존)* |
| 작성 기준 | 수강생용 과제 안내서, Solid Cloud 매뉴얼, 수업 교안과 강의 전사 자료 |
| 검증 시점 | 2026년 12월 9일 클라우드 실험, 12월 13일 로컬 시연과 자동 검사 |

---

## 1. 제품 개요 및 포지셔닝

### 1.1 한 줄 정의
**Suya AI Desk**는 기업이 전사에 생성형 AI(상용 LLM + 사내 경량 sLLM)를 도입할 때 발생하는 **① 부서별 AI 예산 폭주(FinOps), ② 개인정보·기밀(PII) 외부 유출, ③ 서버·업스트림 모델 장애로 인한 업무 중단**을 단일 중앙 검문소(AI Gateway)와 AX 운영 포털(Grafana)로 통제하고, **그 효과를 Solid Cloud 3계층 IaC 인프라에서 정량 수치로 실증하는 AX 운영 플랫폼**이다.

### 1.2 타깃 고객과 페르소나
| 구분 | 대상 | 핵심 고민 (Pain Point) | Suya AI Desk 제공 가치 |
|---|---|---|---|
| **운영 고객** | 중견·대기업 AX/DT 추진팀, 클라우드 운영팀 | 부서별 개별 API 키 발급으로 비용 통제·보안 감사 불가 | 부서별 월 예산 한도 강제, 5섹션 29패널(34블록) Grafana AX 관제 포털, append-only 감사 원장 |
| **보안 담당자** | 정보보안·DevSecOps 담당자 | 직원이 주민번호·사내 키를 AI에 실수 입력, 키 유출 사고 | 캐시·모델 호출 전 PII 정규식 차단(원문 미저장), 즉시 키 로테이션, 망분리·Egress 통제 |
| **실사용자** | 사내 10개 부서 임직원 (가정 5,000명) | 특정 상용 AI 장애 시 업무 전면 중단, 반복 질의 응답 지연 | 서버 이중화(VIP) + `mock-frontier` 장애 시 `mock-sllm` 자동 폴백 + 캐시 초고속 응답 |

### 1.3 검증 범위와 정직한 한계 선언 (Non-Goals)
포트폴리오 및 보고서의 신뢰도를 위해 입증 범위와 비범위를 명확히 구분한다.
- **본 프로젝트가 실측으로 입증하는 범위**:
  - 합성 트래픽·모의 모델 서버 2종(`mock-frontier`, `mock-sllm`)·가정 단가표 환경에서의 **PII 패턴 차단율, 동시 요청 예산 초과 방지 불변식, Redis 프롬프트 캐시 지연/비용 절감 효과, 인프라·앱 2계층 장애 페일오버, PostgreSQL 백업·복원 RPO·RTO, 5대 Terraform 생성·재계획·삭제 및 이전 4대의 재생성 기록**.
- **비범위 (주장하지 않는 항목)**:
  - 실제 유료 상용 LLM의 답변 품질·실제 청구 금액, ML/NER 기반 자유 자연어 PII 완전 탐지, Kubernetes/Patroni 기반 다중 리전 무중단 DB 고가용성.
- **실무 도입 관점 (vs LiteLLM 등 기존 프록시)**:
  - 본 시제품은 AI 게이트웨이의 핵심 운영 원리(PII→캐시→예산→폴백→감사)와 인프라·경제성 트레이드오프를 직접 설계·측정하기 위한 검증 모델이며, 대규모 실무 도입 시에는 검증된 게이트웨이 엔진 위에 본 프로젝트의 **FinOps 정책·SLO 지표·DevSecOps 가드레일**을 결합하는 전략을 취한다.

---

## 2. 규모 가정, 우선순위와 설계 선택

### 2.1 규모 가정과 산정 근거
| 항목 | 설정 수치 | 산정 근거 |
|---|---:|---|
| 전사 임직원 / 일 활성 사용자(DAU) | 5,000명 / 2,500명 (50%) | 전사 AX 도입 확산 단계 중견·대기업 가정 |
| 1인당 일 평균 AI 요청 수 | 20회/일 | 일 **50,000건**, 월(22영업일) **1,100,000건** |
| 초당 요청 수 가정 | 근무 8시간 평균 1.74 RPS | 일 50,000건을 28,800초로 나눈 값이다. 실제 피크 분포는 미확인이다. 도착률 시험에서 설정한 15→35→55 RPS는 평가용 부하 조건이다. |
| 부서 내 반복 질의 비율 | **35%** | 사내 규정·공통 문서 요약·템플릿 질의 반복 가정 (민감도 0/20/35/50% 분석) |
| 모의 토큰 단가 *(가정 단가표)* | Frontier `$3.00 / 1M`, sLLM `$0.40 / 1M` | 상용 대형 모델 대비 사내 경량 모델 약 7.5배 단가 격차 모델링 (평균 1,200 tokens/req) |
| 5대 월 고정비 가정 | `$202` | Medium 3대 `$144`, Small 2대 `$48`, SSD `$10`을 합산한 시나리오 단가다. 특정 사업자의 견적은 별도로 확인해야 한다. |

> **비용 모형** · 5,000명·월 110만 건과 캐시 미스 토큰 중 경량 모델 전환율 15%를 가정했다. 전량 주 모델을 쓰면 월 $3,960이다. 적중률 35%를 가정하면 고정비 $202를 포함해 월 $2,441.38이 들고, 월 $1,518.62(38.3%)가 절감된다. 직원 1인당 총비용은 월 $0.488이다. 손익분기 적중률 5.10%는 경량 전환율을 0%로 둔 별도 조건에서 계산했다. [비용표](finops_analysis.md)

### 2.2 우선순위 1·2위 및 핵심 트레이드오프
- **1순위: 보안·규제** (PII 외부 유출 0건, 부서별 키 격리, append-only 감사 로그, Private 데이터망 분리)
- **2순위: 비용 효율 (FinOps)** (동시 요청 예산 초과 0건, Redis 프롬프트 캐시 비용 `$0` 재사용, 저비용 sLLM 티어링)
- **보조 목표: 가용성** (SLO `99.5%`, Edge/App 2대 이중화 + 업스트림 1회 폴백)

| 의사결정 축 | 선택한 방안 | 포기·양보한 것 (Trade-off) | 선택 근거 |
|---|---|---|---|
| **보안 vs 지연** | PII 검사·예산 예약을 모델 호출 전 동기 실행(Fail-Closed) | 동기 검사에 처리 시간 추가, DB 장애 시 호출 차단(`503`) | 기밀 유출·무제한 과금 방지가 최우선; 지연은 Redis 캐시로 상쇄 |
| **캐시 정교함 vs 신뢰성** | 부서·모델·정책버전 기반 **정확일치 해시 캐시** | 유사 표현에 대한 시맨틱 캐시 적중 포기 | 벡터 DB 비용·오답 재사용·타 부서 정보 누출 원천 차단 |
| **PG16 비동기 복제·수동 승격 vs 동기/Patroni** | Edge 2대 이중화 + **PG16 Primary/Async Hot Standby(`data-core-1/2`) + `pg_promote()` + `psycopg 3` 무재기동 복구** | 승격 시 운영자 개입 필요. 비동기 복제의 손실 가능성과 Redis·관측 호스트의 단일 장애점이 남음 | 계정 쿼터(`8 vCPU/16 GiB`, OPA `<=5 VMs`) 내에서 `4s` 승격·`12s` 무재기동 쓰기 복구 실증 |
| **오케스트레이션 vs 재현성** | **Terraform(CloudStack) + Docker Compose(`host`)** | Kubernetes 오토스케일링(HPA) 제외 | 안내서상 K8s는 선택; 5-VM에서 `ufw` 망분리 + 선언적 IaC 재현성 극대화 |

---

## 3. 기능 요구사항 (Functional Requirements)

| ID | 기능명 | 상세 요구사항 (수락 기준) | 구현·검증 매핑 |
|---|---|---|---|
| **FR-01** | 부서 API 키 인증 | `X-API-Key`를 SHA-256 해시로 대조(키 해시만 저장). 무효·비활성 키는 본문 검증 전 즉시 `401` 반환. DB 불가 시 `503`. | `app/gateway/main.py`, `test_auth_runs_before_body_validation` |
| **FR-02** | PII 정규식 가드레일 | 캐시 조회보다 먼저 실행. 주민번호·전화·이메일·카드·더미키(`sk-`/`AKIA`/`mp_*`) + NFKC·zero-width 우회 탐지 시 `422` 차단. **원문 프롬프트는 DB·Redis·로그 어디에도 미저장**(부서·유형·시각 등 메타데이터 기록). | `app/gateway/pii.py`, `test_pii.py`, `test_4_pii_blocked_422_and_never_stored` |
| **FR-03** | 부서 격리 Redis 프롬프트 캐시 | 키 `mp:v1:{dept}:{model}:{policy_ver}:{sha256(norm_prompt)}`, TTL 600초. 적중 시 `X-ModelPort-Cache: HIT`, 모의 비용 `$0`. 타 부서 동일 질문은 `MISS`. Redis 장애 시 캐시 연결에 실패하면 5초간 회로를 열어 우회(`200`, 우회 처리 지연 별도 측정 필요). | `app/gateway/cache.py`, `test_cache.py`, `test_7_redis_down_graceful_degradation` |
| **FR-04** | 동시성 안전 예산 예약·정산 | `SELECT ... FOR UPDATE`(SQLite 테스트는 `BEGIN IMMEDIATE`)로 모델 호출 전 최대 토큰 비용 선점. 초과 시 `429` 차단. 동시 20스레드 요청에서도 불변식 `spent + reserved <= monthly_budget_usd` 100% 보장. `budget_never_overspent` DB CHECK 제약 병행. | `app/gateway/store.py`, `sql/init.sql`, `test_5b_store_reservation_is_atomic_under_20_threads` |
| **FR-05** | 모의 AI 호출 & 자동 폴백 | 기본 `mock-frontier`(1.5s 타임아웃) 호출. `503`/5xx/타임아웃 시 `mock-sllm`으로 1회 자동 폴백(`fallback=true`, 폴백 응답은 캐시 저장 금지). 양쪽 실패 시 예약금 즉시 해제 후 `502`. | `app/gateway/upstream.py`, `app/mock_llm/main.py`, `test_6*_fallback*` |
| **FR-06** | 관리자 운영·키 로테이션 API | `X-Admin-Key` 인증 필수. `GET /admin/summary`(부서별 예산·캐시·PII·폴백 요약), `POST /admin/keys/{dept}/rotate`(유출 키 즉시 폐기·신규 키 발급 — S4 대응), `POST /admin/upstream-fault`(런타임 장애 주입). | `app/gateway/main.py`, `test_8_key_rotation_old_401_new_200` |
| **FR-07** | 경량 테스트 콘솔 & AX 운영 포털 | `GET /` 단일 HTML 콘솔(해시 CSP, 대시보드·비용 비교·기능 시연 세 탭과 6가지 시나리오) + **Grafana 5섹션 29패널(34블록) AX 운영 포털**(`config/grafana/dashboards/modelport-ax-portal.json`). | `console.html`, `modelport-ax-portal.json` |
| **FR-08** | 백업·복원 자동화 (W14 표준) | `scripts/backup.sh`(`pg_dump`→`.sql.gz`/`.sha256`/`.meta` + 테이블별 행 수·내용 해시) & `scripts/restore.sh`(체크섬 선검증→복원→정합성 대조→`T0/T1/RPO/RTO` 출력, 변조 시 `exit 2`). | `scripts/backup.sh`, `scripts/restore.sh` |

---

## 4. 인프라와 보안 요구사항

### 4.1 Solid Cloud 5-VM HA 3계층 아키텍처 (`8 vCPU / 16 GiB / 100 GiB`)
| VM | 오퍼링 | 고정 사설 IP | 역할 & 실행 스택 | `ufw` 인바운드 허용 (동-서 유일 방화벽) |
|---|---|---|---|-|
| `edge-app-1` | `Medium` (2C/4G) | `192.168.10.10` | Nginx(TLS·LB) + Keepalived `MASTER`(110) + Gateway #1 + `node_exporter` | `22`(VPN/SNAT/VR), `80/443`, `8000`(`edge`·`ops`), `9100`(`ops`), VRRP(`112`) |
| `edge-app-2` | `Medium` (2C/4G) | `192.168.10.11` | Nginx(TLS·LB) + Keepalived `BACKUP`(100) + Gateway #2 + `node_exporter` | `22`(VPN/SNAT/VR), `80/443`, `8000`(`edge`·`ops`), `9100`(`ops`), VRRP(`112`) |
| `data-core-1` | `Small` (1C/2G) | `192.168.10.20` | PostgreSQL 16 Primary + Redis 7 + Exporters + 15분 백업 크론 | `22`(VPN/SNAT/VR), `5432`(`edge-1/2`·`data-core-2`·`ops`), `6379`(`edge-1/2`·`ops`), `9100/9187/9121`(`ops`) |
| `data-core-2` | `Small` (1C/2G) | `192.168.10.21` | PostgreSQL 16 Async Hot Standby (`pg_basebackup -Fp -Xs -R`) + Exporters | `22`(VPN/SNAT/VR), `5432`(`edge-1/2`·`data-core-1`·`ops`), `9100/9187`(`ops`) |
| `model-ops-1` | `Medium` (2C/4G) | `192.168.10.30` | `mock-frontier`(:8001) + `mock-sllm`(:8002) + Prometheus(:9090, 13타깃) + Grafana(:3000, 29패널) + k6 | `22`(VPN/SNAT/VR), `3000`(VPN/SNAT/VR), `8001/8002`(`edge-1/2`만), `9090`(서브넷) |

- **Solid Cloud 실습 환경의 설계 조건**:
  - `cloudstack/cloudstack ~> 0.5.0`, `DefaultIsolatedNetworkOfferingWithSourceNatService` 격리망(고정 사설 IP), `expunge = true`(쿼터 즉시 회수), `data.cloudstack_ipaddress.source_nat` 우회 조회.
  - `securitygroupsenabled = false` 대응: 5-VM Compose에 **`network_mode: host`**를 적용해 Docker가 `ufw`를 우회하지 못하도록 차단.
  - SSH 하드닝: `/etc/ssh/sshd_config.d/00-modelport-hardening.conf`로 OpenSSH first-match-wins 원칙에 따라 `50-cloud-init.conf`보다 우선 적용 (`sshd -T` 검증).
  - 헬스체크 분리: `/healthz`에 DB/Redis 의존성을 제거해 캐시 장애가 VIP/앱 연쇄 다운으로 번지지 않도록 방지(`/readyz` 별도 분리).

### 4.2 보안·DevSecOps 요구사항 (SEC-01 ~ SEC-06)
| ID | 요구사항 | 구현 및 자동 검증 게이트 |
|---|---|---|
| **SEC-01** | 최소 권한 DB·컨테이너 | 앱 전용 DB 롤 `modelport_app`은 `audit_logs` `INSERT/SELECT`만 허용(append-only). 앱 컨테이너는 `USER 10001:10001`, `read_only`, `cap_drop: ALL`, `no-new-privileges`. |
| **SEC-02** | 경계 최소 개방과 TLS | 관리 트래픽의 VPN·주소 변환 경로를 허용하고 DB·Redis 포트는 외부에 직접 포워딩하지 않는다. 외부 진입점에서 Nginx가 TLS를 종료한다. [접근 제어 증빙](../evidence/vm_hardening_ufw_sshd.log) |
| **SEC-03** | 설정 검사 | Terraform 형식·유효성 검사와 TFLint, Trivy의 Terraform 및 Dockerfile 검사, Docker Compose 5개 구성 해석과 특권 모드 확인. |
| **SEC-04** | 정책 검사 | 모의 계획과 정상 예시는 각각 8개 검사를 통과해야 합니다. 의도적으로 위반한 예시는 R1, R2, R3a, R3b, R5a가 차단돼야 합니다. [실행 기록](../evidence/ci_5c0bffb.log) |
| **SEC-05** | 자동화 | GitHub Actions에서 비밀정보, Terraform과 Compose, 컨테이너 이미지, 단위 시험, PostgreSQL 통합 시험을 확인합니다. 실제 변경은 VPN 환경에서 계획을 확인한 뒤 적용합니다. |
| **SEC-06** | 비밀정보와 출처 | 파일 경로와 인코딩을 검사합니다. Gitleaks로 가져온 Git 이력을 검사하고 [오픈소스 목록](../THIRD_PARTY.md)에 버전과 라이선스를 적습니다. |

---

## 5. 핵심 워크플로우 3종 (보고서 도식 기준)

### 5.1 요청 처리 흐름
```text
외부 VPN → 가상 라우터 → 443은 Edge 1, 8443은 Edge 2로 고정 → Nginx
내부 실험 클라이언트 → Keepalived VIP(.100) → 활성 Edge의 Nginx
  → Gateway(#1/#2): [1] SHA-256 키인증(401) → [2] PII 정규식 차단(422, 원문 미저장)
  → [3] Redis 캐시(HIT=$0 / 장애 시 BYPASS) → [4] PG FOR UPDATE 예산 예약(429 / DB장애 503)
  → [5] mock-frontier(1.5s) ─(503/타임아웃)→ mock-sllm 1회 폴백 → PG 정산·감사 기록과 정상 응답 캐시 저장(폴백 제외)
```

### 5.2 IaC · DevSecOps 배포 흐름
```text
코드 수정(1파일 1AI) → git push → GitHub Actions CI(gitleaks · fmt · validate · tflint · trivy · conftest · pytest)
  → 사람 검토 후 VPN PC에서 `terraform plan -out=tf.plan` → `conftest test` → `terraform apply`
  → `./scripts/deploy_to_vms.sh` (5-VM 동기화 · TLS 인증서 · PG16 Primary/Standby · host Compose · Keepalived 기동)
```

### 5.3 장애 및 보안 사고 대응

장애를 주입한 시각, 사용자 요청 실패, 경보 상태, 운영자의 조치와 복구 확인을 기록한다. Prometheus 21개 규칙과 Grafana를 활용한다. 약 1초 간격의 내부 VIP 상태 확인과 k6 채팅 결과를 함께 해석한다. 외부 알림 발송은 검증 범위에서 제외했다.

---

## 6. 정량 검증 및 시나리오 대응

### 6.1 측정 기준과 결과

| 지표 | 판정 기준 | 검증 범위 |
|---|---|---|
| 서비스 가용성 | 게이트웨이에 도달한 `/v1/*` 요청 중 5xx를 실패로 계산한다. 30일 목표는 99.5%다. | 30일 누적 실적은 미측정이다. 연결 초기화·시간 초과는 별도 클라이언트 지표로 확인한다. |
| 응답 지연 | 채팅 성공 응답의 p95가 500ms 미만인지 확인한다. 캐시 적중 요청의 별도 목표는 p95 100ms 이하다. | 110초 개선 시험의 p95는 450.03ms였다. W05 캐시 적중 26.88ms는 단일 요청의 결과다. 캐시 적중 요청만의 p95는 미측정이다. |
| 보안·예산 | 합성 개인정보 요청의 HTTP 200 응답과 동시 요청 예산 초과를 각각 0건으로 유지한다. | S4의 합성 요청 330건과 별도의 예산 동시성 테스트로 확인한다. |
| 부하·병목 | 110초 시험은 10→30→60 VU로 앱 1대·캐시 OFF와 앱 2대·캐시 ON을 비교한다. | 두 변경을 합친 결과다. 75초 시험은 30→60 VU로 앱 1·2대와 캐시 OFF·ON 조합별 1회씩 실행했다. [실험 기록](../evidence/w13_factorial_2x2.log) |
| 백업 복원 | 마지막 백업부터 사고까지의 구간과 사고부터 별도 DB 복원까지의 시간을 측정한다. | 시험에서 각각 3초와 2초였다. 감사 원장 31,059행을 포함한 5개 테이블의 해시를 대조했다. |
| 인프라 재현성 | 5대 전체를 삭제하고 같은 코드에서 재생성한다. | [12월 14일 실측](REBUILD.md)에서 11→0→11→0개, 첫 삭제 완료부터 양쪽 준비 확인까지 약 316초였다. |

### 6.2 시나리오별 목표와 판정

- **[S1 장애](../scenarios/S1_failover_postmortem.md)** · 최대 20명 부하에서 Edge 한 대와 주 모델에 동시에 장애를 주입했다. 내부 VIP 상태 확인은 55회 모두 성공했다. VIP 전환 5초 이내 목표의 정확한 시간은 미측정이다. 채팅은 881/905건 성공(97.35%)으로 99% 목표에 미달했다. 별도 시험에서 Redis 우회 200을 확인했고 PostgreSQL 수동 승격 후 첫 VIP 쓰기 성공까지 중단 시점 기준 12초가 걸렸다.
- **[S4 보안 사고](../scenarios/S4_security_postmortem.md)** · 탐지 3분 이내가 목표였고, 처음 관측한 지 78초 뒤 Prometheus 경보가 발화했다. 5분 이내 교체 목표는 20초 시점에 예약 실행한 조건에서 충족했다. 교체 예정 시각에서 3초가 지난 뒤 구 키 요청 990건이 모두 거부됐다. 최초 차단 시간과 경보 수신 후 실제 사람의 대응 시간은 미측정이다.

---

## 7. 평가 항목별 근거

| 평가 항목 | 배점 | 확인 위치 |
|---|---:|---|
| 기획·요구사항 | 8 | 이 문서 1~3절의 사용자·규모 가정·우선순위 |
| 인프라 설계 | 20 | [5대 구성도](diagrams/architecture-5vm.svg) · [설계 대안](ADR.md) |
| 구축·재현성 | 12 | [5대 재생성](../evidence/solid_ha/lifecycle.jsonl) · [5대 생성](../evidence/terraform_apply.log) · [재계획](../evidence/terraform_plan_nochange.log) · [11개 자원 삭제](../evidence/terraform_destroy_5vm.log) · [4대 재생성](../evidence/4vm_baseline_archive/terraform_repro_rto.log) |
| 검증·수치 | 15 | [부하 실험](../evidence/w13_factorial_2x2.log) · [백업 복구](../evidence/s1_backup_restore.log) · [DB 승격](../evidence/pg_replication_failover.log) |
| 보안·DevSecOps | 10 | [정적 검사](../evidence/terraform_static_ci.png) · [작업 로그](../evidence/ci_5c0bffb.log) · [접근 제어](../evidence/vm_hardening_ufw_sshd.log) · [라이선스](../THIRD_PARTY.md) |
| AI 활용 | 8 | [오류 원인과 교정 기록](../ai-log.md) |
| 창의·상용화 | 7 | [고정비와 사용자당 비용](finops_analysis.md) · [확장 계획](REPORT.md) |
| 시나리오 대응 | 20 | [S1](../scenarios/S1_failover_postmortem.md) · [S4](../scenarios/S4_security_postmortem.md) |

제출본의 공개 저장소 주소는 [README](../README.md)에서 확인할 수 있다.

## 실습 화면과 실제 도입의 구분

[운영 대시보드](../evidence/console_start.png)에서 부서별 사용액을 비교하고 부서를 눌러 [차단 원인](../evidence/console_team_detail.png)을 확인합니다. 빈 모의 환경의 실습 예시, 이번 달 사용량과 이번 시연의 요청은 구분합니다. 사내 계정과의 연결, 첨부 파일 검사, 실제 청구액 대조는 도입 전 과제입니다. [비용 가정과 도입 기준](ADOPTION.md)을 참고하세요.

## 사용량과 요금의 갱신 기준

이 창구에서 새로 생성한 답변의 토큰과 단가를 집계합니다. 공급사에 연결한 회사 프로젝트의 월별 비용은 별도 자료로 조회합니다. 한 부서에 여러 프로젝트를 묶어도 같은 비용을 두 번 합산하지 않습니다. PDF 전용 업무의 비용은 부분 합계로 표시합니다. [자동 집계 기능과 한계](METERING.md)를 참고하세요.
