# Wave 1 구현 지시서 — Antigravity Claude Opus 5.5 담당

## 필독 기준서
- `SPEC.md`
- `CLAUDE.md`
- 수업 표준 참고 (W03~W07, W10, W13, W14 실습 규격 반영)

## 1파일 1AI 소유권 (엄수)
- **Opus 5.5 담당**: `app/`, `config/`, `docker-compose.yml`, `docker-compose.edge.yml`, `docker-compose.data.yml`, `docker-compose.ops.yml`, `scripts/backup.sh`, `scripts/restore.sh`, `tests/`
- **Gemini 담당 (수정 금지)**: `SPEC.md`, `CLAUDE.md`, `.claude/`, `terraform/`, `policy/`, `.github/`, `ai-log.md`, `THIRD_PARTY.md`

## 구현 범위 (Wave 1)
1. **`app/gateway/` (FastAPI AI Gateway)**
   - `SPEC.md` 3~4절 5단계 고정 파이프라인 정확 구현:
     1) 부서 API 키 SHA-256 인증 (`401`)
     2) PII 정규식 가드레일 (주민번호·전화번호·이메일·카드번호·더미 API키 `sk-...`/`AKIA...` — **캐시보다 앞! 탐지 시 원문 절대 미저장**, `422`)
     3) Redis 정확일치 캐시 (`mp:v1:{dept_id}:{model}:{policy_ver}:{sha256(norm_prompt)}`, 적중 시 비용 `$0` + `X-ModelPort-Cache: HIT`, **Redis 장애 시 우회하여 200 유지**)
     4) PostgreSQL 동시성 안전 예산 예약 (`SELECT ... FOR UPDATE`, 초과 시 `429`, **DB 장애 시 Fail-Closed `503`**)
     5) 업스트림 `mock-frontier` 호출 (`timeout=1.5s`, **503 또는 타임아웃 시 `mock-sllm` 1회 자동 폴백 + `fallback=true`**) → 실제 비용 정산 & 감사로그 DB 기록(원문 미저장!) & Redis 캐시 저장
   - 엔드포인트:
     - `POST /v1/chat/completions`
     - `GET /healthz` (**외부 DB/Redis 의존성 제외 — 연쇄 다운 방지!**)
     - `GET /readyz` (PG + Redis 상태 확인)
     - `GET /metrics` (W13 PromQL 호환 `http_requests_total{method,path,status}`, `http_request_duration_seconds_bucket` + `modelport_*` 커스텀 메트릭)
     - `GET /admin/summary` (`X-Admin-Key`)
     - `POST /admin/keys/{dept_id}/rotate` (`X-Admin-Key`, S4 보안사고 대응용 키 즉시 폐기·재발급)
     - `GET /` (단일 파일 경량 HTML 테스트 콘솔 — 부서 선택, 정상/캐시/PII/예산/폴백 테스트 및 `/admin/summary` 실시간 조회)
   - DB 초기화: `app/gateway/sql/init.sql` (합성 4개 부서 + 합성 API 키 시드; 실제 키 아님 명시)
   - 저장소 추상화: 운영은 `psycopg` PostgreSQL `SELECT ... FOR UPDATE`, 로컬 `pytest`는 PostgreSQL 없이도 동일 트랜잭션 락 의미론을 검증하는 SQLite/ThreadLock 스토어로 바로 실행·검증 가능하게 구성!
   - `Dockerfile` (`python:3.12-slim` 고정 태그, `USER 10001` 비루트, `.dockerignore`)

2. **`app/mock_llm/` (파라미터화 모의 LLM 2종)**
   - 환경변수 제어: `MODEL_NAME`, `BASE_LATENCY_MS`, `JITTER_MS`, `FORCE_503`, `UNIT_PRICE_PER_1M`
   - 엔드포인트: `GET /healthz`, `POST /generate`, `POST /admin/fault` (런타임 `force_503` / `latency_ms` 토글 — S1 장애 주입용)
   - 비루트 `Dockerfile` (`USER 10001`) + `.dockerignore`

3. **`config/` (수업 W03~W06·W13 표준 설정)**
   - `config/nginx/nginx.conf`: HTTPS TLS 종료, `edge-app-1`/`edge-app-2` upstream + `max_fails=2 fail_timeout=5s` + `proxy_next_upstream error timeout http_502 http_503`, 1차 `limit_req`
   - `config/keepalived/keepalived.conf.tmpl`: `MASTER`/`BACKUP` + `vrrp_script` (`curl -sf http://127.0.0.1/healthz`), 유니캐스트 전환 옵션 주석 포함
   - `config/prometheus/prometheus.yml` & `alerts.yml`: W13 표준 `page`(14.4x 번레이트) + `ticket`(p95 > 0.5s, `for: 3m`) + PII 급증 알림
   - `config/grafana/provisioning/` & `dashboards/modelport-ax-portal.json`: 가용성 SLO, p95 지연, 캐시 적중률, 모의 절감액, 부서별 예산 소진율, PII 차단, 폴백 횟수 패널

4. **Docker Compose 4종 (`W10` 표준)**
   - `docker-compose.yml` (로컬 전체 통합 실행용)
   - `docker-compose.edge.yml` (VM1/VM2: `gateway` + `nginx` + `node_exporter`)
   - `docker-compose.data.yml` (VM3: `postgres` + `redis` + exporters, 외부 공개 포트 최소화, `service_healthy`)
   - `docker-compose.ops.yml` (VM4: `mock-frontier` + `mock-sllm` + `prometheus` + `grafana`)

5. **백업·복원 스크립트 (`W14` 표준)**
   - `scripts/backup.sh`: `pg_dump` -> `.sql.gz`, `.sha256`, `.meta` (`backup_utc`, `row_counts`) 생성
   - `scripts/restore.sh`: 체크섬 검증 후 신규/복구 DB에 복원하고 `T0`, `T1`, `RPO`, `RTO`, 행 수 정합성 출력

6. **테스트 & 부하 스크립트 (`tests/`)**
   - `tests/unit/test_pipeline.py`: `SPEC.md` 6절 8개 필수 시나리오 전부 `pytest` 검증 (정상, 캐시 적중 $0, 부서 격리 MISS, PII 차단 및 원문 미저장, 동시 20요청 예산 초과 방지, mock-frontier 503 -> mock-sllm 폴백, Redis 장애 우회, 키 로테이션)
   - `tests/load/k6_load.js`: W13 표준 `10 -> 30 -> 60 VU` 단계 부하 (반복 프롬프트 35% + 캐시 OFF/ON 비교 가능)
   - `tests/load/s4_attack.js`: S4 보안사고 모의 (유출 더미 키 + 더미 PII 요청)

## 완료 검증 및 보고
- 프로젝트 루트에서 `python -m pytest -v` 실행해 **전체 PASS** 확인 (필요 시 경량 의존성 설치 후 실행)
- 완료 후 구현 요약 및 테스트 결과를 조율자에게 보고
