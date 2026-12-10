# Engineering Deep-Dive & Technical Interview FAQ — ModelPort Lite

> 클라우드 SRE · 백엔드 · AI 플랫폼 엔지니어 기술 면접에서 나올 수 있는 **10대 날카로운 검증 질문**에 대한 설계 근거와, **3분 라이브 데모 진행 스크립트**를 정리했다.

---

## Part 1. 기술 면접 예상 질문 Top 10 (Red-Team 검증 기반)

### Q1. "월간 예산이라고 해놓고, 월이 바뀌면 `spent_usd`는 어떻게 초기화되나요?"
- **답변**: `departments` 테이블의 `budget_month (YYYY-MM UTC)` 컬럼을 단순 정적 메타데이터로 두지 않고, `reserve()` 트랜잭션의 `SELECT ... FOR UPDATE` 잠금 직후 현재 UTC 월과 비교합니다. 월이 바뀌었으면 잠금 안에서 즉시 `spent_usd = 0, reserved_usd = 0, budget_month = <current_month>`로 원자적 롤오버합니다. 별도 자정 크론잡에 의존하지 않아 크론 실패로 새 달 첫날 전 직원이 `429`를 맞는 사고를 원천 방지합니다. (`app/gateway/store.py`, `tests/integration/test_postgres_concurrency.py`)

### Q2. "예산 `reserve()` 직후 게이트웨이 파드/컨테이너가 OOM이나 `kill -9`로 죽으면 `reserved_usd`가 영구 잠기는 것 아닌가요?"
- **답변**: 정확히 그 장애 모드를 막기 위해 `budget_reservations(request_id, dept_id, amount_usd, expires_at)` 추적 테이블을 추가했습니다.
  1. `reserve()` 시 기본 TTL(`30s`, 업스트림 최대 타임아웃 합계 `frontier 1.5s + sllm 3.0s = 4.5s` 대비 6배 이상 여유)과 함께 예약 행을 기록합니다.
  2. 프로세스가 비정상 종료되어 행이 남더라도, 다음 `reserve()` 호출 시 만료(`expires_at <= now`)된 행을 같은 `FOR UPDATE` 트랜잭션 안에서 자동 회수(lazy reap)하며, `POST /admin/reap-reservations`로도 일괄 정리합니다.
  3. **회수 후 지연 정산 이중차감 방지**: `settle()`/`release()`는 `DELETE FROM budget_reservations WHERE request_id = %s RETURNING amount_usd`로 **실제 삭제된 금액만** `reserved_usd`에서 차감합니다. 이미 TTL 회수된 요청이 뒤늦게 깨어나 정산되더라도 다른 동시 요청의 예약금을 건드리지 않으며, `spent_usd` 또한 잔여 한도를 넘지 않게 안전 정산합니다.

### Q3. "동시성 테스트를 로컬 SQLite로만 돌리면 실제 PostgreSQL MVCC·`FOR UPDATE`와 다르지 않나요? 또 최소권한 DB 계정에서도 정말 동작하나요?"
- **답변**: 맞습니다. SQLite의 `BEGIN IMMEDIATE`는 DB 전체 쓰기 잠금이고 PostgreSQL의 `SELECT ... FOR UPDATE`는 행 잠금(row-level lock)이며, 실제 컨테이너는 슈퍼유저가 아닌 최소권한 `modelport_app`으로 접속합니다. 그래서 GitHub Actions CI(`.github/workflows/ci.yml`)에 **`postgres:16-alpine` + `02-app-role.sh` 최소권한 `modelport_app` 전용 잡(`postgres-concurrency`)**을 추가해, 20개 스레드 `threading.Barrier` 동시 폭주, 월 롤오버, 만료 회수 후 지연 정산 안전성, 원자적 멱등성(`409`/`422`), 무중단 키 교체, 그리고 **`DELETE FROM audit_logs` 권한 거부(append-only 실증)**를 매 푸시마다 실제 DB에서 자동 검증합니다.

### Q4. "실제 토큰 사용량이 초기 예약금(`reserve_usd`)보다 크게 나오면 어떻게 처리하나요?"
- **답변**: 실제 응답 비용 `actual_usd`가 `reserve_usd`보다 커서 부서 월 한도를 미세하게 넘는 엣지 케이스에서도 DB `CHECK (spent_usd + reserved_usd <= monthly_budget_usd)` 제약 위반으로 500 오류가 터지지 않게 안전하게 상한 처리하되, **초과분(`budget_overrun_usd`)을 전용 Prometheus 카운터 `modelport_budget_overrun_usd_total`과 구조화 경고 로그로 노출**합니다. 운영자는 이 지표가 0을 넘으면 `app/gateway/config.py`의 `max_completion_tokens`(기본 `256`) 보수 마진을 상향하거나 감사 테이블에 별도 `overrun_usd` 컬럼을 확장할 수 있습니다.

### Q5. "클라이언트가 타임아웃으로 같은 POST 요청을 동시에 2번 재시도하면 이중 과금되지 않나요?"
- **답변**: 두 계층으로 방어합니다.
  1. **Nginx 계층**: `proxy_next_upstream` 기본 정책으로 비멱등 `POST`는 이미 업스트림에 전달된 경우 재전송하지 않습니다.
  2. **게이트웨이 계층 (Stripe 규격 원자적 선점)**: 클라이언트가 `Idempotency-Key` 헤더를 보내면 업스트림 호출 **이전**에 `INSERT INTO idempotency_records (..., body_sha256, status='in_progress') ON CONFLICT DO NOTHING`으로 키를 원자적 선점합니다.
     - 동시 재시도가 경합하면 두 번째 요청은 **`HTTP 409 Conflict` (`idempotency_in_progress`)**로 차단되어 이중 과금이 원천 불가능합니다.
     - 동일 키로 다른 요청 본문을 보내면 **`HTTP 422` (`idempotency_payload_mismatch`)**로 차단합니다.
     - 완료 후 재전송은 추가 과금 없이 `X-ModelPort-Idempotent-Replay: true`로 저장 응답을 반환하며, 일시적 `429`/`502`/`503` 실패 시에는 선점 행을 해제해 키 영구 잠금을 방지합니다.

### Q6. "보안 키를 교체할 때(`POST /admin/keys/{dept}/rotate`) 정상 서비스 중인 사내 클라이언트가 순간적으로 401 폭탄을 맞지 않나요?"
- **답변**: 사고 대응과 정기 교체를 구분해 지원합니다.
  - **S4 키 유출 사고(기본값 `grace_seconds=0`)**: 보안팀이 즉시 폐기를 원할 때 구 키를 `< 1초` 만에 전 노드에서 `401` 차단합니다.
  - **정기 무중단 교체(`{"grace_seconds": 300}`)**: 구 키에 `expires_at = now + 300s` 유예 만료 시각을 부여해 새 키를 롤아웃하는 동안 구·신 키가 안전하게 공존하고 유예 종료 후 자동 폐기됩니다.

### Q7. "PII 가드레일이 정규식 기반이면 우회되거나 정상 숫자를 오탐하지 않나요? 그리고 LLM 출력에 PII가 섞여 나오면요?"
- **답변**:
  - **오탐 제거 & 5-VM 클린 재실측**: 초기 4-VM Solid Cloud S4 테스트에서 `Math.random()` 소수점 16자리가 카드번호로 오탐(`card 140건`)되는 문제를 포착했고, 즉시 **Luhn 체크섬 + 소수점/연속숫자 경계 배제(`(?<![\d.])`)**를 적용해 **5-VM S4 클린 재실측(`1,677` 요청, `checks 100.00% 1,821/1,821`, `card 12건` — 소수점 오탐 0건)**으로 완전 재입증했습니다.
  - **우회 강화 & 콘솔 422 분리**: NFKC(전각 `０１０` → `010`), 제로폭 문자 제거, **유니코드 하이픈(`U+2010..U+2015`) ASCII 정규화**, 하이픈 생략 13자리 달력 유효 주민번호, **혼합 구분자**, **15자리 Amex 카드**, **`+82` 국제번호**를 모두 차단하며 ReDoS 방어를 위해 `max_prompt_chars`를 정규식보다 먼저 검사합니다. 웹 콘솔(`console.html`)에서도 `HTTP 422`를 `error.type`별로 엄격 분리해 `pii_detected`만 PII 차단 카운터에 집계하고 `idempotency_payload_mismatch`는 요청 키 충돌로 분리 표시합니다.
  - **양방향 방어 및 정직한 경계**: 업스트림 응답 텍스트에도 `redact_pii()`를 실행해 `[REDACTED:<TYPE>]` 마스킹 및 `X-ModelPort-Output-Redacted: true` 헤더를 반환합니다. 검증 코퍼스 외의 비정형 자연어 문맥 기밀(예: 연봉 텍스트)이나 Base64 인코딩은 정규식 한계로 명시했고, 5만 명 확장 시 Stage 2.5 한국어 NER/DLP 결합 로드맵을 `docs/ADR.md`에 문서화했습니다.

### Q8. "Keepalived VIP 전환은 내부망 기준인데, 외부 VPN에서 들어오는 `443` 트래픽도 자동 전환되나요? 그리고 DB Primary가 죽으면요?"
- **답변**: 정직하게 두 계층을 구분해 말씀드리겠습니다.
  1. **Edge North-South vs East-West VIP**: Solid Cloud 2.0(CloudStack 학생 쿼터)의 단일 Source NAT IP(`10.0.1.105`)는 외부 `443` 포트를 단일 사설 IP(`192.168.10.10`)에만 정적 포워딩할 수 있어 외부 포트는 `443→edge-app-1`, `8443→edge-app-2`로 분리했습니다. Keepalived VRRP VIP(`.100`) 전환은 내부망 기준 실측(Before 단일 Edge `20초` `HTTP 000` 중단 → After 동시 20-VU 부하 중 `/healthz` `55/55 HTTP 200`, 실시간 채팅 `881/905 = 97.35%`, `0 5xx`, `396` 폴백; VRRP 전환/선점 복귀 순간의 진행 중 TCP reset `24건`도 투명하게 규명)이며, 상용 클라우드 이전 시 매니지드 ALB/NLB로 대체합니다.
  2. **PostgreSQL 16 Primary → Standby 무재기동 자동 복구**: 5-VM HA 업그레이드에서 `data-core-2` Hot Standby(`replay_lag_bytes=0`)를 추가하고, 게이트웨이에 `PG_HOST=.20,.21` + `psycopg 3` `target_session_attrs=read-write`를 적용했습니다. Primary 중단 시 Fail-Closed(`503`)로 무과금 호출을 0건 봉쇄한 뒤, `SELECT pg_promote(true, 60)`(`4초`) 직후 **컨테이너 재기동·`.env` 수정 없이 `12초` 만에 양쪽 Edge 쓰기 복구(`5/5` 카나리 무손실)**를 실증했습니다. (비동기 복제 + 수동 승격 한계는 상용 Patroni/etcd로 확장.)

### Q9. "k6 부하 테스트에서 Improved의 RPS가 올랐는데, 앱 증설(1→2대) 덕분인가요 캐시(OFF→ON) 덕분인가요? 그리고 왜 p95는 크게 안 줄었나요?"
- **답변**: 두 요인을 분리하기 위해 **동일 조건(75s, `REPEAT_RATIO=0.35`, 매 실험 전 `Redis FLUSHDB`)에서 `2×2` 통제 요인 실험(`evidence/w13_factorial_2x2.log`)**을 직접 실측했습니다.
  1. **기여도 정량 분리**: `1app_off(34.40 RPS, avg 409.4ms, $0.000242)` → `1app_on(38.39 RPS +11.6%, avg 288.3ms -29.6%, $0.000170 -29.8%)` vs `2app_off(34.96 RPS +1.6%, avg 401.5ms -1.9%, p95 459.1ms -8.0ms)` → `2app_on(38.70 RPS +12.5%, avg 282.8ms -30.9%, p95 451.9ms -15.2ms)`. **평균 지연·RPS 상승의 ~90%와 단가 절감의 100%는 Redis 캐시 기여**이며, **2대 Edge 수평 확장은 꼬리 지연(`p95 -8~10ms`) 완화와 N+1 무중단 가용성 확보**가 핵심 가치입니다.
  2. **분위수·부하 모델(Closed vs Open) & CPU 스로틀링**: 반복 질의가 `~34%`이므로 `p95`는 항상 `mock-frontier(350±50ms)` MISS 구간 꼬리에 위치합니다. Closed-Model 한계를 보완하기 위해 **Open-Model(`ramping-arrival-rate 15→55 req/s`, `2,812 reqs`, `dropped_iterations=0`, `p95 453.4ms`)**과 **cgroup v2 CPU 제한 실험(`0.25 vs 1.00 CPU` → `45.87→221.69 RPS 4.83×`, `p95 1,803.8→340.7ms -81.1%`)**까지 별도 실증했습니다. 또한 110초 시험 오류 `0/3,556`건은 30일 누적 가용성 SLO `99.5%`(미측정)와 엄격히 분리해 보고합니다.

### Q10. "왜 Docker Compose에서 `network_mode: host`를 썼나요? 보안상 컨테이너 격리가 약해지지 않나요?"
- **답변**: Solid Cloud 2.0은 `securitygroupsenabled = false` 환경이라 VM 간 동-서(East-West) 방화벽을 오직 호스트 `ufw`에 의존합니다. Docker 기본 브리지 포트 매핑(`ports: "5432:5432"`)을 쓰면 Docker가 `iptables` `PREROUTING`/`DOCKER-USER` 체인을 선점해 **`ufw deny` 규칙을 완전히 우회**해 DB/Redis가 내부망 전체에 열려버립니다. `network_mode: host` + `127.0.0.1`/사설 IP 명시 바인딩으로 `ufw`를 100% 강제하는 동시에, 컨테이너 내부는 비루트 `USER 10001:10001`, `read_only: true`, `cap_drop: ALL`, `no-new-privileges`로 보강해 양쪽 보안을 균형 있게 잡았습니다.

---

## Part 2. 면접관/평가자 대상 3분 라이브 데모 스크립트

1. **0:00~0:30 — 아키텍처 & 실시간 헬스 스트립**:
   - 로컬 실행(`uvicorn` 또는 `docker compose up`) 후 `http://localhost:8000/` 접속.
   - 상단 `/readyz` 실시간 3분할 헬스 스트립(실제 연결 백엔드 기반: 클라우드 `PG 정상 · Redis 정상` / 로컬 `SQLite 정상 · 로컬캐시 정상`)과 **5단계 파이프라인 클릭 기술 스펙 드로어**(`04 팀 예산 체크` 클릭 → `SELECT ... FOR UPDATE + 월 롤오버 + TTL 회수` 즉시 확인).
2. **0:30~1:15 — 15초 자동 투어 (`▶ 15초 자동 투어` 1클릭)**:
   - ① `02 중복 질문 0원 체험`: 1회차 `MISS` vs 2회차 `HIT $0` **Before/After 비교 카드**(속도 `4~6×` 향상, 비용 `$0`) 확인.
   - ② `03 개인정보 유출 차단`: 주민번호 + 전각 `０１０` 우회 문자가 **보안 X-Ray 스캐너**에서 실시간 하이라이트되고 서버에서 `HTTP 422` 차단 + **Zero-Persistence 영수증**(원문 DB/Redis 0건 저장) 출력.
   - ③ `04 예산 폭주 30셀 매트릭스`: 인사팀(`$0.01` 한도)에 30건 동시 발사 → 에메랄드(`200`) / 로즈(`429`) 실시간 점등으로 `spent + reserved <= $0.01` 불변식 시각화.
3. **1:15~2:15 — 운영 인사이트 3축(`[운영 인사이트]` 탭) & FinOps ROI·멱등성**:
   - 상단 **`[운영 인사이트 · 세컨드 브레인 · 표준 템플릿]`** 탭 전환 → ① **결정론적 운영 브리핑(`/v1/ops/briefing`)**에서 `확정 지출(spent_usd)` vs `미정산 예약(reserved_usd)` 분리 진단 확인 → ② **`[근거 문서 · ADR-001]`** 클릭해 세컨드 브레인 출처(`docs/ADR.md`) 확인 → ③ **표준 워크플로우 추천기**에서 `[템플릿 입력창에 적용]` 클릭해 5단계 가드레일을 그대로 통과시키며 `실측 표본 수집 전 → 실측 표본 1건`으로 전이되는 과정 시연.
   - 하단 **호출 규모 환산 스위치**(`실측 1× → 월 100만 콜`) 및 `Idempotency-Key 포함` 재전송(`$0 중복방지`), 관리자 키 미연결 시 막히지 않는 **Dry-Run 시뮬레이션** 확인.
4. **2:15~3:00 — SEED v3 정량 디자인 감사 · DevSecOps & Solid Cloud 실측 증빙 마무리**:
   - `evidence/seed_design_dom_audit.json`(당근 SEED v3 시맨틱 토큰 적용으로 렌더링 고유 색상 `26/27→12색`, 글자 크기 `12→7종`, 반경 `6→4종`, `default-src 'none'` CSP 위반 `0건`) 제시.
   - GitHub Actions 5개 녹색 잡(Gitleaks, Blocking Trivy Config + OPA 5/5 차단 + Promtool 21규칙, **Multi-Stage Docker Build + Commit SHA + Blocking Trivy Image**, Unit **80건**, **Real PostgreSQL 16 `modelport_app` 동시성·RBAC 2건 = 총 82건**)과 `docs/ADR.md`, `scenarios/S1`, `scenarios/S4` 제시로 마무리.
