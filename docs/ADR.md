# Architecture Decision Records (ADR) — Suya AI Desk

> 본 문서는 **Suya AI Desk**의 핵심 인프라·백엔드·보안·FinOps 설계 선택을 **채택 이유 · 기각 대안 · 되돌림 기준(Reversal Threshold) · 검증 근거** 형식으로 기록한다.

---

## ADR-001: 부서 월 예산 동시성 제어 — PostgreSQL `SELECT ... FOR UPDATE` + 월 자동 리셋 + TTL 회수기

- **상태**: Accepted (Wave 1 Red-Team 하드닝 반영 완료)
- **맥락**: 여러 임직원이 동시에 AI 요청을 보낼 때(30~100 동시 요청) 부서별 월 예산 한도(`monthly_budget_usd`)를 단 `$0.0001`도 초과 승인하지 않아야 하며, 월말→월초 자동 이월과 프로세스 강제 종료(`kill -9`/OOM) 시 고아 예약금(`reserved_usd`) 누수를 방지해야 한다.
- **결정**:
  1. PostgreSQL 단일 트랜잭션 내 `SELECT ... FROM departments WHERE dept_id = %s FOR UPDATE` 행 잠금으로 동시 경합을 직렬화한다.
  2. 스키마 수준 `CHECK (spent_usd + reserved_usd <= monthly_budget_usd)` 제약으로 애플리케이션 버그가 있어도 DB가 초과 커밋을 거부하게 이중 방어한다.
  3. `budget_month (YYYY-MM UTC)`가 현재 UTC 월과 다르면 잠금 트랜잭션 내부에서 `spent_usd = 0, reserved_usd = 0`으로 원자적 롤오버한다.
  4. `budget_reservations(request_id, dept_id, amount_usd, expires_at)` 추적 테이블을 도입해, 예약 직전 만료 행을 지연 회수(lazy reap)하고 `POST /admin/reap-reservations` 운영 엔드포인트로도 고아 예약금을 즉시 정리한다. 또한 `settle()`/`release()`는 `DELETE FROM budget_reservations WHERE request_id = %s RETURNING amount_usd`로 **실제 삭제된 금액만 `reserved_usd`에서 차감**하므로, TTL 만료 후 뒤늦게 도착한 정산 요청이 다른 동시 요청의 예약금을 이중 차감하는 경쟁 조건을 원천 차단한다.
  5. `idempotency_records(dept_id, idem_key, body_sha256, status)`에 `INSERT ... ON CONFLICT DO NOTHING` 원자적 선점(`in_progress`)을 적용해 동시 중복 재시도는 `HTTP 409 Conflict`로, 동일 키에 다른 본문을 보낸 오용은 Stripe 규격과 동일하게 `HTTP 422`로 차단한다.
  6. 모든 PostgreSQL 통합 테스트는 슈퍼유저가 아니라 `02-app-role.sh`로 생성된 **최소권한 `modelport_app` 역할**로 실행하며, `DELETE FROM audit_logs`가 `InsufficientPrivilege`로 거부됨을 매 CI마다 자동 증명한다.
- **기각한 대안**:
  - **Redis Lua 원자적 토큰 버킷**: 지연은 더 낮지만 Redis는 휘발성 캐시 계층이며(본 아키텍처에서 Redis 장애 시 `BYPASS` 허용), 예산 원장까지 Redis에 두면 캐시 장애가 과금 무결성 붕괴로 전이된다.
  - **애플리케이션 메모리 락(`asyncio.Lock`)**: 2대 이중화(`edge-app-1`/`edge-app-2`) 환경에서 노드 간 상태가 공유되지 않아 즉시 Race Condition이 발생한다.
- **되돌림 기준 (Reversal Threshold)**: 단일 부서 트래픽이 지속적으로 **`> 300 RPS`**를 넘어 `departments` 단일 행 잠금 대기가 `p95 > 50ms`를 유발할 때, **하이브리드 원장(Redis Cluster 사전 예약 버킷 + PostgreSQL 비동기 배치 정산 + 영구 장애 시 PG 폴백)**으로 전환한다.
- **검증 근거**: `tests/integration/test_postgres_concurrency.py` (GitHub Actions `postgres:16-alpine` 실 DB 20스레드 Barrier 동시성·롤오버·TTL 회수 검증), `tests/unit/test_redteam_hardening.py`.

---

## ADR-002: 계층별 장애 모드 분리 — PG16 Primary-Standby + Fail-Closed(`503`) · 예산 80% Soft-Cap · Redis `BYPASS`

- **상태**: Accepted (5-VM HA 업그레이드 반영 완료)
- **맥락**: AI 게이트웨이의 하위 의존성(PostgreSQL 16 Primary/Standby, Redis 7, 상용 LLM 업스트림)이 장애를 일으킬 때 모든 의존성을 동일하게 Fail-Open 또는 Fail-Closed로 처리하면 보안·비용·가용성 중 하나가 무너진다.
- **결정**:
  - **PostgreSQL 16 비동기 복제와 쓰기 복구** · 주 서버와 대기 서버를 게이트웨이의 다중 호스트 목록에 등록하고 `target_session_attrs=read-write`를 적용했다. 쓰기 가능한 DB가 없는 동안에는 503을 반환한다. 주 서버 중단 시점부터 수동 승격 완료까지 4초, VIP에서 첫 쓰기 성공까지 12초가 걸렸다. 이후 두 Edge 경로의 쓰기 성공을 확인했다. 대기 서버로 아직 전송되지 않은 쓰기는 장애 시 손실될 수 있다.
  - **Redis 장애** · 캐시 연결 실패를 감지하면 재시도 없이 우회하고 5초간 재접속을 유예한다. Redis 단독 중단 시험에서 `BYPASS`와 HTTP 200을 확인했다. 우회가 추가한 지연은 이 시험에서 따로 측정하지 않았다.
  - **상용 Frontier 장애 (`503`/타임아웃) → 경량 `sllm` 1회 자동 폴백 (`HTTP 200`)**: 폴백 응답은 품질 차이로 인한 캐시 오염을 막기 위해 Redis에 저장하지 않는다.
  - **예산 80% 정책** · `SOFT_BUDGET_DOWNGRADE=true`일 때 예산 사용률이 기준에 도달하면 경량 모델로 전환한다. 모의 토큰 단가 차이는 약 87%다. 비용표의 경량 모델 전환율 15%는 민감도 분석을 위한 가정이다.
  - **`/healthz` vs `/readyz` 분리**: `/healthz`는 의도적으로 DB/Redis를 검사하지 않아 Redis 장애가 Keepalived VIP 강등이나 정상 컨테이너 연쇄 재시작으로 번지지 않게 하며, `/readyz`는 `backends: {store, cache}`를 함께 반환해 실제 연결 백엔드(PostgreSQL/SQLite · Redis/로컬캐시/비활성)를 콘솔에 정확히 노출한다.
- **기각한 대안**:
  - **전 의존성 Fail-Open**: DB 중단 시 부서 한도 초과 과금과 유출 키 통과가 발생해 1순위 목표(보안·규제)에 위배된다.
  - **`/healthz`에 Redis 체크 포함**: Redis 1대 재시작만으로 정상 `edge-app-1/2` 양쪽이 동시에 다운 판정되는 캐스케이드 장애를 유발한다.
- **되돌림 기준**: 무인 자동 페일오버와 엄격 RPO=0이 필수인 미션 크리티컬 상용 전환 시, 수동 `pg_promote()` 대신 **Patroni + etcd/Consul 합의 기반 자동 승격 + HAProxy** 및 Redis Sentinel/Cluster로 확장한다.
- **검증 근거**: `evidence/pg_replication_failover.log` (`4s` 승격 · `12s` 무재기동 쓰기 RTO · `5/5` 카나리 무손실), `scenarios/S1_failover_postmortem.md`, `tests/unit/test_pipeline.py`, `tests/unit/test_redteam_hardening.py`.

---

## ADR-003: 부서 격리 정확일치 프롬프트 캐시 vs 벡터 시맨틱 캐시

- **상태**: Accepted
- **맥락**: 사내 반복 질의(규정·템플릿·FAQ)의 중복 과금을 제거하되, 타 부서 기밀 교차 유출과 유사 문장 오답 반환을 막아야 한다.
- **결정**: 캐시 키를 `mp:v1:{dept_id}:{model}:{policy_ver}:{sha256(norm_prompt)}`로 고정하고 `TTL = 600s`, Redis `maxmemory 256mb` + `allkeys-lru`를 적용한다. PII 검사는 반드시 캐시 조회보다 먼저 실행한다.
  - **메모리 추정** · 일 50,000건을 8시간에 균등 배분하면 10분당 평균 약 1,042건이다. 모두 고유한 캐시 키이고 한 건이 2KB라면 값 자체는 약 2.1MB다. 50,000건이 한꺼번에 적재되면 약 100MB이며, 키·자료구조의 부가 메모리와 실제 응답 길이에 따라 달라진다.
- **기각한 대안**:
  - **벡터 기반 유사도 캐시** · 임베딩 연산이 추가되고, 연도나 조건 한 가지가 다른 질문에 잘못된 답을 재사용할 위험이 있다. 이번 실험은 정규화한 질문이 같은 경우만 다뤘다.
  - **전사 공용 캐시(부서 키 제외)**: 재무팀이 질의한 내부 문맥 응답이 타 부서로 반환될 수 있는 멀티테넌트 격리 위반 위험이 존재한다.
- **되돌림 기준**: 월간 호출량이 **`> 1,000만 건`**을 넘고 오프라인 평가셋(1,000+ 쌍)에서 오답률 `< 0.5%`가 증명된 읽기 전용 사내 FAQ 도메인에 한해 부서별 opt-in 시맨틱 캐시 레이어를 추가한다.
- **검증 근거** · 같은 질문에 개발팀 첫 요청은 MISS 369.25ms, 두 번째는 HIT 26.88ms·모의 비용 $0, 재무팀 첫 요청은 MISS 360.01ms였다. [부서별 캐시 검증](../evidence/w05_cache_miss_vs_hit.log)
- **효과 비교** · 110초 시험은 앱 증설과 캐시 사용을 합쳐 평균 지연 34.6%, 요청당 평균 모의 비용 31.0% 감소를 기록했다. 별도 2×2 실험에서는 각 조건을 30→60 VU로 75초씩 한 번 실행했다. 앱 1대에서 캐시를 켰을 때 평균 지연은 29.6%, 요청당 평균 모의 비용은 29.8% 감소했고 처리량은 11.6% 증가했다. [기준선](../evidence/k6_baseline.json) · [개선안](../evidence/k6_improved.json) · [네 조건의 실험 기록](../evidence/w13_factorial_2x2.log)

---

## ADR-004: Solid Cloud 5-VM HA (`8 vCPU / 16 GiB`) 내부 Keepalived VRRP VIP vs 외부 클라우드 L4 LB

- **상태**: Accepted *(인프라 제약 투명 공개)*
- **맥락**: Solid Cloud 2.0(Apache CloudStack, 실제 계정 한도 `8 vCPU / 16 GiB`) 환경에서 Edge 게이트웨이 2대(`edge-app-1/2`, `Medium 2C/4G × 2`)와 PostgreSQL 16 Primary/Standby(`data-core-1/2`, `Small 1C/2G × 2`) 및 `model-ops-1`(`Medium 2C/4G`) 5-VM 고가용성 토폴로지를 100% Terraform IaC로 구현해야 한다.
- **결정** · 내부 격리망에서 두 Edge가 Keepalived로 가상 IP를 공유한다. 로컬 Nginx와 Gateway를 점검하며 Nginx가 양쪽 게이트웨이로 요청을 분산한다. 실제 VIP 소유 노드와 요청을 처리한 백엔드는 따로 확인한다.
- **정직한 제약 공개 (Solid Cloud 2.0 North-South 포트포워딩 & Keepalived 선점형 Failback)**:
  - 실습 환경에서 외부 443은 Edge 1, 8443은 Edge 2로 각각 고정 포워딩했다. 내부 VIP에서 시험한 자동 전환은 이 외부 443 경로에 적용되지 않는다.
  - 복합 장애 시 내부 VIP의 상태 확인은 55회 모두 성공했으나, 905건의 채팅에서 연결 초기화 15건과 시간 초과 9건이 발생했다. 선점 복귀를 억제하는 `nopreempt`를 다음 시험에서 검토한다. [S1 원본](../evidence/s1_simultaneous_drill.log)
- **기각한 대안** · 하나의 고정 진입점만 사용하면 해당 프록시가 중단될 때 우회 경로가 없다. 고정 주소로 수행한 시험에서는 처음 실패한 뒤 20초 만에 성공 응답이 돌아왔다.
- **되돌림 기준**: AWS/GCP/NCP 등 상용 퍼블릭 클라우드 이전 즉시 Keepalived VRRP를 제거하고 매니지드 **ALB/NLB + Auto Scaling Group(또는 Kubernetes Ingress + HPA)**으로 대체한다.
- **검증 근거**: `config/keepalived/keepalived.conf.tmpl`, `evidence/s1_before_single_edge.log`(`20s` 중단) vs `evidence/s1_curl_probe.log`(`55/55 HTTP 200`) · `evidence/s1_simultaneous_drill.log`(`881/905 HTTP 200`, `0 5xx`, `396` 폴백).

---

## ADR-005: 결정적 다층 PII 가드레일(NFKC · Zero-Width · Luhn · 출력 마스킹) vs ML/NER 파이프라인

- **상태**: Accepted (Wave 1 Red-Team 하드닝 반영 완료)
- **맥락**: 사내 프롬프트 유출 차단은 `p95` 지연 예산을 해치지 않으면서(`<= 5ms`), 오탐(정상 소수점·주문번호 차단)과 우회(전각 숫자, 제로폭 문자, 하이픈 생략 주민번호, 응답 출력 내 PII 에코)를 최소화해야 한다.
- **결정**:
  1. **전처리**: `max_prompt_chars` 길이 상한을 정규식 실행 **이전**에 검사해 과도한 CPU 사용 위험을 줄이고, `NFKC` 정규화 + 제로폭 문자(`\u200b\u200c\u200d\u2060\ufeff\u00ad`) 제거 + **유니코드 하이픈(`U+2010..U+2015`, `U+2212` 등) ASCII `-` 정규화** 후 스캔한다.
  2. **정밀 패턴 5군**: ① 주민등록번호(하이픈·유니코드 하이픈·달력 유효성 검증된 13자리 연속 숫자), ② 신용카드번호(16자리 혼합 구분자 + **15자리 Amex `34xx/37xx`**, **Luhn 체크섬 + 소수점/연속숫자 배제 `(?<![\d.])`** — 과거 `Math.random()` 소수점 오탐 근본 해결), ③ 휴대전화(국내 `01x` 및 **`+82` 국제번호**, 하이픈·공백·점·혼합 구분자), ④ 이메일, ⑤ API 키(`sk-`, `AKIA`, `mp_demo_`/`mp_live_`).
  3. **양방향 보호**: 입력 적발 시 `HTTP 422` 차단 + 원문 미저장(`audit_logs` 스키마에 원문 컬럼 자체가 없음), 업스트림 응답 출력에 우연히 PII가 포함되면 `redact_pii()`로 `[REDACTED:<TYPE>]` 마스킹 후 `X-ModelPort-Output-Redacted: true` 헤더와 함께 반환(`modelport_output_pii_redacted_total` 계측).
- **탐지 범위와 정직한 한계 (Bypass Matrix)**:
  | 공격/입력 유형 | Suya AI Desk 처리 | 비고 |
  |---|---|---|
  | 주민번호·전화·이메일·카드·API 키 등 구조화 패턴 | 합성 시험의 유효 키 요청에서 `pii_detected` 422 응답 확인 | 시간 조건이 없는 감사 테이블 누적값 78건을 확인. Redis 키 10개 표본과 전체 값의 지정 패턴 4개 검사 범위는 [S4 기록](../scenarios/S4_security_postmortem.md) 참조 |
  | 전각 숫자(`０１０`) · 제로폭 문자(`\u200b`) 난독화 | **검증 코퍼스 기준 100% 차단 (`422`)** | NFKC + ZW + 대시 정규화 후 탐지 |
  | 정상 소수점(`0.1234567890123456`) · Luhn 무효 15/16자리 난수 | **오탐 0건 (`200`)** | Luhn + `(?<![\d.])` 검증 |
  | 업스트림 응답 내 PII 에코 | **자동 마스킹 (`[REDACTED]`)** | `X-ModelPort-Output-Redacted: true` |
  | Base64/Hex 인코딩 유출, 한글 자연어 문맥 기밀("김부장 연봉 1억 2천") | **현재 비범위(한계 명시)** | 상용 확장 시 Stage 2.5 Presidio/KoNER 추가 |
- **되돌림 기준**: 규제 산업(금융·의료) 실서비스 적용 시, 현재의 결정적 스캐너를 **Fast-Path 1차 필터(`< 3ms`)**로 유지한 채 2차 계층에 경량 한국어 NER/DLP 마이크로서비스를 직렬(고위험 부서) 또는 비동기 감사(저위험 부서)로 결합한다.
- **검증 근거**: `app/gateway/pii.py`, `tests/unit/test_pii.py`, `tests/unit/test_redteam_hardening.py`.


---

## ADR-006: 오픈소스 에이전트 하네스(`PydanticAI`) & LiteLLM/Portkey 벤치마킹 멀티 프로바이더 어댑터

- **상태**: Accepted (v6 업그레이드 반영 완료)
- **맥락**: AI 게이트웨이에 "실제 LLM(OpenAI/Anthropic) 크로스벤더 폴백"과 "W14 AIOps 읽기/승인 분리 진단 에이전트"를 결합하되, 5-VM 경량 환경(Data 2 GiB / Edge 4 GiB) 메모리 제약과 0-키 CI/과제 재현성을 훼손하지 않아야 한다.
- **결정**:
  1. **에이전트 하네스 — `pydantic-ai-slim[openai,anthropic]==2.79.0` (MIT)**:
     - 읽기 전용 관측 도구(`inspect_cluster_health`, `inspect_finops_ledger`, `inspect_security_signals`, `search_ops_second_brain`)는 자율 실행(`@agent.tool`), 변경 도구(`reap_expired_reservations`, `rotate_compromised_api_key`, `recover_upstream_fault`)는 프레임워크 레벨 **`@agent.tool(requires_approval=True)`**로 선언해 사람이 승인한 뒤에만 변경 도구를 실행하는 **`DeferredToolRequests` / `DeferredToolResults`** HITL 게이트를 구성했다.
     - **`UsageLimits(request_limit=5, tool_calls_limit=8, total_tokens_limit=12000)`**로 모델 요청 수와 도구 호출 수, 토큰 사용량에 상한을 뒀다.
     - `AGENT_MODEL=deterministic`(기본값, CI/평가자 0키)에서는 PydanticAI 공식 **`FunctionModel`**이 동일한 `Agent`·도구·승인 게이트를 $0로 실행하며, `AGENT_MODEL=auto` + `.env` 키 주입 시 즉시 실 OpenAI/Anthropic LLM으로 전환된다.
  2. **게이트웨이 핫패스 — LiteLLM/Portkey 패턴 벤치마킹 경량 멀티 프로바이더 어댑터**:
     - `UPSTREAM_MODE=mock`(기본값, k6/S1/CI 재현)과 `UPSTREAM_MODE=live`(OpenAI `frontier` → 장애/80% Soft-Cap 시 Anthropic Claude `sllm` 크로스벤더 자동 폴백)를 `httpx.AsyncClient` 직접 어댑터로 구현해 핫패스 메모리·CPU 오버헤드를 최소화했다.
     - 실 LLM 모드에서는 `pydantic-ai-slim` 동반 오픈소스 **`genai-prices`**로 모델별 입력/출력 분리 비용을 추정하고, `GET /v1/usage/me`와 `Authorization: Bearer` 인증으로 공식 OpenAI Python SDK(`base_url` 1줄 교체)의 팀별 셀프 사용량 집계를 지원한다.
     - **OpenAI SSE 스트리밍(`stream=true`) 보안 우선 설계**: 클라이언트가 `"stream": true`를 요청해도 5단계 가드레일(인증·입력 PII·캐시·예산 예약·**출력 `redact_pii()` 마스킹**)을 모두 완료한 뒤 OpenAI 규격 `chat.completion.chunk` SSE 프레임(`X-Accel-Buffering: no`)과 `[DONE]`을 송출한다. 토큰 분할 전송 중 주민번호·전화번호가 두 청크에 걸쳐 유출되는 Split-Token PII 누출을 줄이면서 공식 OpenAI SDK(`stream=True`) 호환성을 확보했다.
     - **추론 매개변수** · 주 모델에는 응답 길이와 추론 수준을 설정하고, 경량 모델에는 추가 추론을 끄는 옵션을 적용한다. 부하 실험의 속도와 단가는 모의 모델 기준이다.
- **기각한 대안**:
  - **별도 프록시 서비스 추가** · 적은 수의 모델을 다루는 이번 과제에서는 운영할 구성 요소와 의존성을 줄이기 위해 직접 어댑터를 선택했다.
  - **다중 에이전트 프레임워크** · 이번 과제의 진단과 승인 경로는 단일 에이전트로 구성할 수 있어 복수 에이전트 간 상태 조정은 제외했다.
- **되돌림 기준**: 100개 이상의 상용/사내 LLM 프로바이더 라우팅과 다중 에이전트 워크플로우가 필요해지는 5만 명 규모 확장 시, LiteLLM Proxy + Temporal/Pydantic-Graph 영속 체크포인트 DB로 분리 확장한다.
- **검증 범위** · `tests/unit/test_agent_and_usage.py`에서 도구 호출과 승인 흐름·응답 형식·캐시 계약을 점검한다. Solid Cloud의 부하와 장애 시험에는 모의 모델을 사용했다. 실제 모델별 응답 품질과 청구 금액은 이 실험의 측정 대상에 포함되지 않는다.

---

## ADR-007: 부서별 집계와 도입 비용 추정을 구분합니다

- **결정** 직원은 인증된 자기 부서의 월별 집계를 봅니다. 전체 부서는 관리자 권한이 있어야 조회합니다. 별도 기간인 이번 시연은 현재 페이지에서 직접 보낸 요청만 합산합니다.
- **필요한 이유** 전체 기간의 처리 건수를 이번 달 예산 옆에 두면 같은 기간이라고 오해할 수 있습니다. `GET /v1/usage/month`는 예산과 동일한 UTC 월 경계에서 답변 수·재사용·차단·응답 실패를 셉니다. 월이 바뀌고 첫 지출이 발생하기 전에는 지난달 예산 사용액을 표시하지 않습니다.
- **조회와 조치** 월별 사용량 조회는 서버에 기록을 쓰지 않습니다. 예산 해제나 키 교체에는 별도 관리자 권한이 필요합니다. 자동 진단은 조치를 제안하고, 승인 여부는 사람이 결정합니다. 연결 해제 시 이전 진단 응답을 버립니다.
- **비용 판단** 요금과 상태는 프로그램으로 계산합니다. 재사용 추정액에는 이전 답변의 모의 비용만 더하고, 저렴한 모델을 쓴 경우는 별도로 표시합니다. 운영비를 포함한 도입 여부는 사용자가 조건을 바꾼 가정으로 비교합니다.
- **한계** 같은 부서 안에서 문서 열람 권한이 다른 상황은 구현하지 않았습니다. 업무용 문서를 연결하기 전에는 사용자 권한과 버전을 확인해야 합니다. 개인 계정의 대화와 파일 원문은 조회하지 않습니다. 연결한 회사 계정의 요금 보고서는 ADR-009에 따라 별도로 조회합니다.
- **검증** [부서와 요청 흐름](diagrams/team-usage.svg) · [월 경계와 권한 시험](../tests/unit/test_agent_and_usage.py) · [별도 프로그램의 요청 결과](../evidence/request_path_local.log)

## ADR-008: 운영 현황을 먼저 보고 필요한 경우에만 시연합니다

첫 화면에서 사용액과 답변 수를 비교하고, 선택한 부서의 잔액과 차단 이유를 확인합니다. 비용 비교는 가정값만 바꿉니다. 실제 질문을 보내는 동작은 기능 시연 탭에 있습니다.

비어 있는 모의 환경에서는 [로컬 요청 161건](../scripts/record_dashboard_example.py)으로 만든 읽기 전용 예시를 표시합니다. 접근 권한이나 서버 응답을 확인하지 못한 경우에는 예시를 실제 데이터로 대신 표시하지 않습니다. 실제 기록은 별도의 이번 달 화면에서 조회합니다. 이번 시연은 현재 페이지에서 보낸 요청만 더합니다. 화면을 열거나 예시를 보는 동안에는 답변 생성 요청을 보내지 않는지 브라우저에서 검사했습니다.

## ADR-009: 회사 앱 사용량과 공급사 보고서를 별도로 확인합니다

같은 질문이 이 창구와 공급사의 보고서에 모두 잡힐 수 있습니다. 따라서 대시보드의 사용료 추정액과 공급사 금액을 더하지 않습니다. 공급사 보고서는 부서 매핑에 포함된 회사 프로젝트와 워크스페이스만 집계합니다. 조회한 월 누계를 이전 값에 더하지 않고 교체합니다.

- 이 창구에서 같은 답변을 돌려주면 새 토큰이 들지 않습니다. 공급사가 자체적으로 재사용한 입력은 단가가 달라질 수 있어 따로 기록합니다.
- 공개 환율은 통화쌍으로만 조회합니다. 실패하면 마지막 기준일을 표시하고, 이전 값이 없으면 달러로 표시합니다. 요청 처리와 환율 조회를 분리했습니다.
- 문서 읽기는 전용 프로젝트로 구분합니다. PDF의 문장과 이미지가 이미 토큰에 반영된 경우 임의의 파일당 단가를 더하지 않습니다.
- 기존 PostgreSQL의 열 추가는 관리자 권한으로 적용합니다. 이 변경을 위해 앱 계정에 스키마 변경 권한을 주지 않습니다. [설정과 검증](METERING.md)

## 추가 결정 · 12월 14일 두 경로와 모델 분리

별도 부하 분산 장비를 추가하면 가상 서버 자원 한도를 넘길 수 있다. [두 경로 클라이언트](../app/dual_entry.py)는 같은 호스트의 두 TLS 포트를 미리 등록하고 연결 단계에서만 다른 쪽을 한 번 시도한다. 두 번째 주소가 성공하면 60초 동안 먼저 선택해 실패한 주소의 응답 대기를 줄인다. 첫 요청 지연과 기존 브라우저의 단일 주소 의존성은 남는다.

[각 요청 서버의 예비 모델](../config/edge-local-model.yml)은 공유 장애 원인을 줄이는 대신 요청 서버의 CPU를 나눠 쓴다. 운영 환경에서 예비 모델을 상시 실행할 비용과 품질 차이는 모의 단가만으로 판단할 수 없다. 측정 조건, DB의 수동 승격과 한계는 [재구축 기록](REBUILD.md)에 정리했다.
