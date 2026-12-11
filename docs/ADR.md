# Architecture Decision Records (ADR) — ModelPort Lite

> 본 문서는 **ModelPort Lite**의 핵심 인프라·백엔드·보안·FinOps 설계 선택을 **채택 이유 · 기각 대안 · 되돌림 기준(Reversal Threshold) · 검증 근거** 형식으로 기록한다.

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
  - **PostgreSQL 16 Streaming Replication + Fail-Closed (`HTTP 503`)**: `data-core-1`(Primary `.20`) → `data-core-2`(Hot Standby `.21`) 물리 WAL 스트리밍 복제(`modelport_repl` 최소권한 + `scram-sha-256` HBA + `wal_keep_size=512MB`)를 구성하고, 게이트웨이 연결 풀(`psycopg 3`)에 `PG_HOST=192.168.10.20,192.168.10.21` + **`target_session_attrs="read-write"`**를 적용했다. Primary 중단 구간(승격 완료 전)에는 무제한 과금·폐기 키 악용 방지를 위해 **Fail-Closed(`HTTP 503`)**로 차단하되, `SELECT pg_promote(true, 60)`(`4초`) 직후 **게이트웨이 재기동이나 `.env` 변경 없이 `12초` 만에 양쪽 Edge가 새 Primary(`.21`)를 자동 발견해 쓰기를 복구**한다. *(단, 비동기 복제(`async`)와 수동 `pg_promote()`이므로 네트워크 단절·디스크 급사 시 미전송 WAL 손실 가능성을 정직하게 명시한다.)*
  - **Redis 장애 → Graceful Degradation (`BYPASS`, `HTTP 200`)**: 캐시는 성능·비용 최적화 계층이며 `REDIS_HOST=192.168.10.20`을 `PG_HOST` 멀티호스트와 독립 유지한다. `Retry(NoBackoff(), 0)` + `200ms` 소켓 타임아웃 + `5s` 서킷브레이커로 요청당 우회 지연을 `<= 0.25s`로 제한한다.
  - **상용 Frontier 장애 (`503`/타임아웃) → 경량 `sllm` 1회 자동 폴백 (`HTTP 200`)**: 폴백 응답은 품질 차이로 인한 캐시 오염을 막기 위해 Redis에 저장하지 않는다.
  - **예산 80% Soft-Cap 도달 (`SOFT_BUDGET_DOWNGRADE=true`) → `sllm` 정책 다운그레이드**: 부서 예산이 80%를 초과하면 전면 차단(`429`) 전에 경량 모델(`$0.40/1M`, 단가 87% 절감)로 자동 전환해 업무 연속성과 FinOps 목표(15% sLLM 오프로딩)를 동시 달성한다.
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
  - **메모리 용량 산정**: 5,000명(일 50,000건, 10분 창 평균 ~350~2,000 고유 질의 × 평균 응답+메타 `~2 KB`) 기준 10분 활성 워킹셋은 `~4~10 MB` 수준이며, 최악 피크(`50,000 고유 키 × 2 KB ≈ 100 MB`)에서도 `256 MB` 한도 이내에 안전하게 수용된다.
- **기각한 대안**:
  - **벡터 시맨틱 캐시(Embedding + pgvector/Qdrant)**: 임베딩 모델 추론 비용·지연이 추가되고, "2025년 매출"과 "2026년 매출"처럼 코사인 유사도가 `0.97` 이상이지만 답이 완전히 다른 질의에서 오답을 반환할 위험이 크다.
  - **전사 공용 캐시(부서 키 제외)**: 재무팀이 질의한 내부 문맥 응답이 타 부서로 반환될 수 있는 멀티테넌트 격리 위반 위험이 존재한다.
- **되돌림 기준**: 월간 호출량이 **`> 1,000만 건`**을 넘고 오프라인 평가셋(1,000+ 쌍)에서 오답률 `< 0.5%`가 증명된 읽기 전용 사내 FAQ 도메인에 한해 부서별 opt-in 시맨틱 캐시 레이어를 추가한다.
- **검증 근거**: Solid Cloud 5-VM 실측 — W05 단건 `dev #1 MISS 369.25ms ($0.000234) → dev #2 HIT 26.88ms (13.7×, $0) → fin #3 MISS 360.01ms` 부서 격리 증명(`evidence/w05_cache_miss_vs_hit.log`), k6 110s 합산 캐시 적중률 `34.39%` · 평균 지연 `-34.6%` · 모의 단가 `-31.3%`(`evidence/k6_improved.json`), **통제 `2×2` 요인 실험(`evidence/w13_factorial_2x2.log`)에서 캐시 단독 효과 평균 지연 `-29.6%` · RPS `+11.6%` · 단가 `-29.8%` 분리 입증**.

---

## ADR-004: Solid Cloud 5-VM HA (`8 vCPU / 16 GiB`) 내부 Keepalived VRRP VIP vs 외부 클라우드 L4 LB

- **상태**: Accepted *(인프라 제약 투명 공개)*
- **맥락**: Solid Cloud 2.0(Apache CloudStack, 실제 계정 한도 `8 vCPU / 16 GiB`) 환경에서 Edge 게이트웨이 2대(`edge-app-1/2`, `Medium 2C/4G × 2`)와 PostgreSQL 16 Primary/Standby(`data-core-1/2`, `Small 1C/2G × 2`) 및 `model-ops-1`(`Medium 2C/4G`) 5-VM 고가용성 토폴로지를 100% Terraform IaC로 구현해야 한다.
- **결정**: 내부 격리 네트워크(`192.168.10.0/24`)에서 `edge-app-1`(Prio 110)과 `edge-app-2`(Prio 100)가 Keepalived VRRP VIP `192.168.10.100`을 공유하며, `chk_modelport` 스크립트가 **로컬 Nginx(`127.0.0.1/healthz`)와 로컬 FastAPI Gateway(`127.0.0.1:8000/healthz`) 둘 다** 점검해 한쪽이라도 죽으면 VIP를 즉시 넘긴다. Nginx는 양쪽 게이트웨이(`192.168.10.10:8000`, `.11:8000`)로 L7 분산한다.
- **정직한 제약 공개 (Solid Cloud 2.0 North-South 포트포워딩 & Keepalived 선점형 Failback)**:
  - CloudStack의 기본 Isolated Network Source NAT IP(`10.0.1.105`)는 가상 라우터에서 단일 공인 포트(`443`)를 **단일 사설 IP(`192.168.10.10`)에만 포트포워딩**할 수 있고, 외부에서 직접 VRRP VIP(`.100`)로 매핑하는 클라우드 네이티브 L4 LB 리소스가 학생 쿼터에 제공되지 않는다. 따라서 외부 VPN 경로는 `443 → edge-app-1`, `8443 → edge-app-2`로 분리 포워딩했고, VIP 페일오버는 내부망(`model-ops-1` → `https://192.168.10.100`)에서 계측했다.
  - 또한 동시 20-VU S1 실측에서 VRRP Failover(`13:22:15Z`)와 선점형 Failback(`13:22:58Z`) 순간 진행 중 HTTP/2 소켓 `24/905 (2.65%)`이 `connection reset by peer`로 절단됨을 직접 포착했다(HTTP `5xx` 0건). 상용 VRRP 운영에서는 `nopreempt` 설정으로 불필요한 Failback 절단을 제거하는 것이 정석이다.
- **기각한 대안**: 단일 Edge VM 구성(실측 `20s` 전면 `HTTP 000` 중단), 수동 웹 콘솔 LB 설정(IaC 100% 재현성 위반).
- **되돌림 기준**: AWS/GCP/NCP 등 상용 퍼블릭 클라우드 이전 즉시 Keepalived VRRP를 제거하고 매니지드 **ALB/NLB + Auto Scaling Group(또는 Kubernetes Ingress + HPA)**으로 대체한다.
- **검증 근거**: `config/keepalived/keepalived.conf.tmpl`, `evidence/s1_before_single_edge.log`(`20s` 중단) vs `evidence/s1_curl_probe.log`(`55/55 HTTP 200`) · `evidence/s1_simultaneous_drill.log`(`881/905 HTTP 200`, `0 5xx`, `396` 폴백).

---

## ADR-005: 결정적 다층 PII 가드레일(NFKC · Zero-Width · Luhn · 출력 마스킹) vs ML/NER 파이프라인

- **상태**: Accepted (Wave 1 Red-Team 하드닝 반영 완료)
- **맥락**: 사내 프롬프트 유출 차단은 `p95` 지연 예산을 해치지 않으면서(`<= 5ms`), 오탐(정상 소수점·주문번호 차단)과 우회(전각 숫자, 제로폭 문자, 하이픈 생략 주민번호, 응답 출력 내 PII 에코)를 최소화해야 한다.
- **결정**:
  1. **전처리**: `max_prompt_chars` 길이 상한을 정규식 실행 **이전**에 검사해 ReDoS/CPU 소진 공격을 원천 봉쇄하고, `NFKC` 정규화 + 제로폭 문자(`\u200b\u200c\u200d\u2060\ufeff\u00ad`) 제거 + **유니코드 하이픈(`U+2010..U+2015`, `U+2212` 등) ASCII `-` 정규화** 후 스캔한다.
  2. **정밀 패턴 5군**: ① 주민등록번호(하이픈·유니코드 하이픈·달력 유효성 검증된 13자리 연속 숫자), ② 신용카드번호(16자리 혼합 구분자 + **15자리 Amex `34xx/37xx`**, **Luhn 체크섬 + 소수점/연속숫자 배제 `(?<![\d.])`** — 과거 `Math.random()` 소수점 오탐 근본 해결), ③ 휴대전화(국내 `01x` 및 **`+82` 국제번호**, 하이픈·공백·점·혼합 구분자), ④ 이메일, ⑤ API 키(`sk-`, `AKIA`, `mp_demo_`/`mp_live_`).
  3. **양방향 보호**: 입력 적발 시 `HTTP 422` 차단 + 원문 미저장(`audit_logs` 스키마에 원문 컬럼 자체가 없음), 업스트림 응답 출력에 우연히 PII가 포함되면 `redact_pii()`로 `[REDACTED:<TYPE>]` 마스킹 후 `X-ModelPort-Output-Redacted: true` 헤더와 함께 반환(`modelport_output_pii_redacted_total` 계측).
- **탐지 범위와 정직한 한계 (Bypass Matrix)**:
  | 공격/입력 유형 | ModelPort Lite 처리 | 비고 |
  |---|---|---|
  | 구조화 주민번호(하이픈/무하이픈/유니코드 대시)·전화(혼합 구분자/`+82`)·이메일·Luhn 유효 15/16자리 카드·API키 | **검증 코퍼스 기준 100% 차단 (`422`)** | 원문 DB/Redis 0건 저장 (`test_pii.py` + `test_redteam_hardening.py`) |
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
     - 읽기 전용 관측 도구(`inspect_cluster_health`, `inspect_finops_ledger`, `inspect_security_signals`)는 자율 실행(`@agent.tool`), 변경 도구(`reap_expired_reservations`, `rotate_compromised_api_key`, `recover_upstream_fault`)는 프레임워크 레벨 **`@agent.tool(requires_approval=True)`**로 선언해 프롬프트 인젝션으로도 승인 우회가 불가능한 **`DeferredToolRequests` / `DeferredToolResults`** HITL 게이트를 구성했다.
     - **`UsageLimits(request_limit=5, tool_calls_limit=8, total_tokens_limit=6000)`**로 에이전트 무한루프를 하드 제한했다.
     - `AGENT_MODEL=deterministic`(기본값, CI/평가자 0키)에서는 PydanticAI 공식 **`FunctionModel`**이 동일한 `Agent`·도구·승인 게이트를 $0로 실행하며, `AGENT_MODEL=auto` + `.env` 키 주입 시 즉시 실 OpenAI/Anthropic LLM으로 전환된다.
  2. **게이트웨이 핫패스 — LiteLLM/Portkey 패턴 벤치마킹 경량 멀티 프로바이더 어댑터**:
     - `UPSTREAM_MODE=mock`(기본값, k6/S1/CI 재현)과 `UPSTREAM_MODE=live`(OpenAI `frontier` → 장애/80% Soft-Cap 시 Anthropic Claude `sllm` 크로스벤더 자동 폴백)를 `httpx.AsyncClient` 직접 어댑터로 구현해 핫패스 메모리·CPU 오버헤드를 최소화했다.
     - 실 LLM 모드에서는 `pydantic-ai-slim` 동반 오픈소스 **`genai-prices`**로 모델별 입력/출력 분리 실단가를 정산하고, `GET /v1/usage/me`와 `Authorization: Bearer` 인증으로 공식 OpenAI Python SDK(`base_url` 1줄 교체)의 팀별 셀프 사용량 집계를 지원한다.
     - **OpenAI SSE 스트리밍(`stream=true`) 보안 우선 설계**: 클라이언트가 `"stream": true`를 요청해도 5단계 가드레일(인증·입력 PII·캐시·예산 예약·**출력 `redact_pii()` 마스킹**)을 모두 완료한 뒤 OpenAI 규격 `chat.completion.chunk` SSE 프레임(`X-Accel-Buffering: no`)과 `[DONE]`을 송출한다. 토큰 분할 전송 중 주민번호·전화번호가 두 청크에 걸쳐 유출되는 Split-Token PII 누출을 원천 차단하면서 공식 OpenAI SDK(`stream=True`) 호환성을 확보했다.
     - **추론 모델 방어 (`gpt-6.2-sol` & `claude-haiku-5-5`)**: GPT-6 계열에는 `max_completion_tokens >= 1024` + `reasoning_effort="low"`(에이전트 툴콜은 `OpenAIResponsesModel`)를, 저지연 백업 `sLLM`(`claude-haiku-5-5`)에는 `thinking: {"type": "disabled"}`를 적용해 추론 토큰 고갈로 인한 빈 응답(`502`)을 원천 차단하고 백업 응답 지연을 절반 이하로 단축했다.
- **기각한 대안**:
  - **풀 `litellm` 프록시 내장**: 200MB+ 메모리 오버헤드로 2 GiB Small VM에 부담을 주고, 직접 설계·검증한 5단계 동시성 예산/PII 파이프라인을 불투명하게 대체함.
  - **LangGraph / CrewAI**: 30개 이상 무거운 의존성 대비 단일 트리아지·승인 하네스에 과설계(Over-engineering).
- **되돌림 기준**: 100개 이상의 상용/사내 LLM 프로바이더 라우팅과 다중 에이전트 워크플로우가 필요해지는 5만 명 규모 확장 시, LiteLLM Proxy + Temporal/Pydantic-Graph 영속 체크포인트 DB로 분리 확장한다.
- **검증 근거**: `app/gateway/agent.py`, `app/gateway/upstream.py`, `app/gateway/main.py`, `tests/unit/test_agent_and_usage.py` (8/8 PASS — OpenAI GPT-6 `gpt-6.2-sol` Chat/Responses API + OpenAI SSE `stream=true` 가드레일·캐시 계약 포함), 실 OpenAI `gpt-6.2-sol` ↔ Anthropic `claude-haiku-5-5` 크로스벤더 폴백 및 실 PydanticAI Responses API 툴콜 실증 완료.

---

## ADR-007: 정량 예측(Custom ML · Read-Only 데이터 뷰) 계층과 생성형 LLM 리포팅(AI Gateway) 계층의 역할 분리

- **상태**: Accepted (엔터프라이즈 데이터·AI 의사결정 레퍼런스 아키텍처 반영)
- **맥락**: 제조·유통(CPG) 기업의 원자재 시황·구매 의사결정 어시스턴트처럼 시계열 가격 예측치, 누적 오차율(MAPE), 변수 기여도(기상·환율·유가·변동성 가중치)를 구매·생산·영업·마케팅·R&D 등 여러 부서가 자연어로 조회·요약할 때, 생성형 LLM에게 수치 예측이나 쓰기 권한이 열려 있는 DB 쿼리를 직접 맡기면 ① 환각 수치로 인한 구매 의사결정 오류, ② 자동 생성 쿼리의 원장 훼손(`DROP`/`DELETE`), ③ 비공개 계약 단가·담당자 연락처(PII)의 외부 모델 유출, ④ 아침 입찰 시간대 동일 시황 반복 질의로 인한 API 비용 급증이 동시에 발생한다.
- **결정**:
  1. **계산·예측과 자연어 해석의 엄격한 2계층 분리**: 시계열 예측값, 오차율(APE/MAPE), 피처 중요도, 예산·통계 집계는 결정론적 ML/통계 파이프라인과 읽기 전용(`SELECT` 전용) 데이터 뷰에서만 산출하고, LLM은 검증된 정량 스냅샷을 입력받아 의사결정 리포트(상승/하락 시나리오 요약)만 작성하도록 제한해 임의 산술 계산으로 인한 수치 환각 위험을 줄인다.
  2. **5단계 거버넌스 게이트웨이 강제 경유**: 정량 뷰 요약 요청이라 하더라도 예외 없이 `ModelPort Lite`의 5단계 파이프라인(부서 키 인증 → 캐시 선행 PII 차단 → 부서 격리 Redis 캐시 → `SELECT ... FOR UPDATE` 예산 예약 → 주력 `frontier` 장애 시 경량 `sllm` 1회 폴백)을 통과시킨다.
  3. **3계층 권한 분리 — ① 정량 뷰 읽기 전용 · ② 게이트웨이 원장 최소권한 · ③ 운영 조치 HITL 승인 (W07 · W14)**:
     - **Tier 1 정량 예측 뷰 조회 권한**: 시계열 예측·MAPE·피처 기여도 뷰에 대해서는 **`SELECT` 전용** 권한만 허용한다(원천 ERP/분석 테이블 `INSERT`/`UPDATE`/`DELETE`/DDL 권한 없음).
     - **Tier 2 게이트웨이 거래 원장 계정 (`modelport_app`)**: 정상 요청 파이프라인의 자동 예산 선점·정산과 승인된 키 교체를 위해 `departments`(`SELECT`/`UPDATE`), `budget_reservations`·`idempotency_records`(`SELECT`/`INSERT`/`UPDATE`/`DELETE`), `api_keys`(`SELECT`/`INSERT`/`UPDATE` — `DELETE` 금지) 권한과 감사 원장 `audit_logs` **append-only(`INSERT`/`SELECT` 전용, `UPDATE`/`DELETE` 금지)** 최소 권한을 갖는다(`app/gateway/sql/02-app-role.sh`).
     - **AIOps 운영 상태 변경 도구**: 고아 예약금 강제 회수·유출 키 즉시 교체·업스트림 장애 복구 등 운영 조치는 `PydanticAI` `@agent.tool(requires_approval=True)` 사람 승인(HITL) 없이는 실행되지 않는다.
- **기각한 대안**:
  - **프롬프트만으로 LLM에게 시계열 가격 예측까지 직접 요청**: 수치 일관성과 오차율(MAPE) 검증이 불가능하며 동일 입력에도 예측 숫자가 흔들려 현업 의사결정 근거로 사용할 수 없다.
  - **부서별 현업 대시보드에서 외부 상용 LLM API 직접 호출**: 협력사 담당자 개인정보 유출 통제, 아침 피크 시간대 부서 내 반복 질의 캐싱(`HIT $0`), 부서별 월 예산 상한 강제가 모두 불가능해진다.
- **되돌림 기준**: 읽기 전용 정량 조회 대상을 실시간 사내 데이터 웨어하우스(예: Athena / PostgreSQL Read Replica) Text-to-SQL로 확장할 경우, 현재의 정적 Read-Only 스냅샷 뷰를 **SQL AST 파서(`SELECT` 단일 문장·허용 뷰 화이트리스트·`statement_timeout 3s`·최대 반환 행 수 강제) 전용 읽기 계정**으로 승격한다.
- **검증 근거**: `docs/diagrams/cpg-mlops-llm-governance.svg`, `app/gateway/ops_hub.py` (`CURATED_WORKFLOWS` 읽기 전용 정량 컨텍스트 스냅샷 및 5단계 가드레일 보존 계약), `app/gateway/sql/02-app-role.sh` (`modelport_app` 최소권한 검증), 공개 CPG MLOps–LLM 연동 아키텍처 벤치마킹(`THIRD_PARTY.md` 참조).
