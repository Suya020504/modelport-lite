# 시나리오 S1 포스트모템 — 인프라(edge-app-1) + 업스트림(mock-frontier) + Redis 복합 장애 대응

> **작성 규격**: W14 공식 7섹션 포스트모템 + 원인 3분류(트리거 · 잠재 · 증폭)  
> **실측 일시**: **2026-12-08 15:38:43 ~ 15:40:42 UTC (2026-12-09 00:38:43 ~ 00:40:42 KST)** · Solid Cloud 2.0 4-VM 실환경 완료

---

## 1. 사건 요약 (Summary)
- **일시 (UTC / KST)**: `2026-12-08T15:38:43Z ~ 15:40:42Z` (`2026-12-09 00:38:43 ~ 00:40:42 KST`)
- **대상 서비스**: ModelPort Lite AI Gateway (`POST /v1/chat/completions`, HTTPS Keepalived VIP `192.168.10.100`)
- **장애 유형**: S1 — k6 단계 부하(`10→30→60 VU`) 검증 직후 ① `edge-app-1` Nginx·Keepalived 중단, ② `mock-frontier` `force_503=true` 장애 주입, ③ `data-core-1` Redis 컨테이너 중지 **순차 3중 장애 드릴** *(※ k6 피크 부하와 동시 장애를 겹쳐 채팅 성공률 `>= 99%`를 계측한 것이 아니라 각 장애 계층을 분리·순차 실측함)*
- **사용자 영향**:
  - **개선 전 *(설계 대조 / 로컬 실측)***: 단일 Edge 구성 시 수동 복구 전까지 연결 실패(`curl 000`), 폴백 미구현 시 `502/503`, 로컬 Redis 중단 시 `redis-py` 기본 재시도로 요청당 `~7.6s` 지연 발생.
  - **개선 후 (Keepalived VIP + Nginx Upstream + sLLM 1회 폴백 + Redis 5초 서킷브레이커)**:
    - `edge-app-1` 중단 시 `model-ops-1`에서 실행한 **내부 VIP 1초 `curl` 프로브** 기준 **`curl 000` 1회(`t+8s`) 후 `2초` 만에 `edge-app-2`로 VIP 승격 및 `/healthz` `200 OK` 복귀(`t+10s`, 45회 중 44회 성공 = 97.8%)**.
    - `mock-frontier` `force_503=true` 구간 채팅 호출에서 **`HTTP 200 OK` (`X-ModelPort-Fallback: true`, `model_used=sllm`, `fallback_reason=http_503`, 비용 `$0.000237 → $0.0000212`)** 정상 유지.
    - `Redis` 중단 구간에서 **`HTTP 200 OK` (`X-ModelPort-Cache: BYPASS`)** 정상 유지 및 Prometheus `ModelPortRedisDegraded` 경보 `FIRING` 확인.
- **에러 버짓 소진량 (SLO 99.5%, 30일 허용 216분 = 12,960초 기준)**: VIP 전환 2초 중단 = 월간 에러버짓의 **`0.015%`** 소진 (Grafana 5분 가용성 SLI **`100.00%`**, `ModelPortAvailabilityBurnRateHigh` 미발화).

---

## 2. 타임라인 (초 단위 Solid Cloud 실측 기록)

| 시각 (UTC / KST) | 경과 | 구분 | 이벤트 및 관측 근거 (`evidence/s1_curl_probe.log` · `s1_app_redis_drill.log` · Grafana) |
|---|---:|---|---|
| `15:38:43Z` (`00:38:43`) | `T+00s` | 프로브 개시 | `model-ops-1`에서 `verify_s1_curl_probe.sh` 1초 간격 `https://192.168.10.100/healthz` 계측 시작 (`edge-app-1`/`edge-app-2` 정상 `200`, `~11ms`) |
| `15:38:51Z` (`00:38:51`) | `T+08s` | 장애 주입 ① (감지) | `edge-app-1` `keepalived` 및 `nginx` 중지 → 내부 VIP 1초 프로브에서 **첫 `HTTP 000` (연결 실패, `1.001s`)** 포착 |
| `15:38:53Z` (`00:38:53`) | `T+10s` | 자동 완화 ① | `edge-app-2` Keepalived VIP `.100` 승격 완료 → **첫 `HTTP 200` 복귀 (`11.5ms`, `X-ModelPort-Node: edge-app-2`)**, **완화 소요 `2초`** *(이후 `t+12s~16s` `edge-app-1` 표시는 `edge-app-2` Nginx가 살아있던 `edge-app-1:8000`으로 분산한 백엔드 식별 헤더임 — W03 VIP 소유 vs 백엔드 구분)* |
| `15:39:08Z` (`00:39:08`) | `T+25s` | 노드 복구 ① | `edge-app-1` `nginx`·`keepalived` 재기동 → 양 노드 라운드로빈(`edge-app-1`/`edge-app-2`) 무중단 재합류 |
| `15:39:38Z` (`00:39:38`) | `T+55s` | 장애 주입·완화 ② | `POST /admin/upstream-fault`로 `mock-frontier` `force_503=true` 주입 → `/v1/chat/completions` 호출 시 **`200 OK` + `X-ModelPort-Fallback: true` + `X-ModelPort-Model: sllm`** 자동 폴백 성공 후 정상 복구 |
| `15:39:39Z` (`00:39:39`) | `T+56s` | 장애 주입·완화 ③ | `data-core-1` `redis` 컨테이너 중지 → 호출 시 **`200 OK` + `X-ModelPort-Cache: BYPASS`** 우회 성공, Prometheus `ModelPortRedisDegraded` 경보 발화 확인 후 Redis 재기동 |
| `15:40:38Z` (`00:40:38`) | `T+115s` | 백업·복원 검증 | `backup.sh` 스냅샷(`263,499B`, `audit_logs 7,100행`) → 카나리 1행 삽입(`T0=15:40:40Z`) → `restore.sh` 복원(`T1=15:40:42Z`): **RPO `2초` · RTO `2초` · 테이블 3종 해시 100% `OK`**, 6B 변조 아카이브 **`exit 2`** 거부 확인 |

---

## 3. 원인 분석 — 3분류 (Trigger · Latent · Amplifying)

| 원인 분류 | 분석 내용 |
|---|---|
| **트리거 원인 (Trigger)** | ① `edge-app-1` Nginx·Keepalived 중단, ② `mock-frontier` 업스트림 `503` 장애 주입, ③ `data-core-1` Redis 컨테이너 중지 |
| **잠재 원인 (Latent)** | 개선 전 단일 Edge 구성에서는 서버 중단 시 VIP·LB 우회 경로가 없고, `/healthz`에 Redis/DB 헬스체크가 결합되어 있으면 캐시 장애만으로 정상 게이트웨이까지 연쇄 다운될 위험 존재 |
| **증폭 원인 (Amplifying)** | 고부하 상태에서 `redis-py` 기본 재시도(요청당 `~7.6s` 지연)가 겹치면 워커 스레드가 고갈되어 전체 `p95` 지연과 `5xx`가 폭증함 *(단위 테스트 사례 #3에서 `Retry(NoBackoff(), 0)` + 5초 서킷브레이커로 사전 교정)* |

---

## 4. 잘된 점과 아쉬운 점 (What Went Well / What Went Poorly)
- **잘된 점**:
  - `/healthz`(liveness)와 `/readyz`(readiness)를 분리해 Redis 중단 중에도 Keepalived VIP 강등이나 게이트웨이 재시작 없이 `200 OK (BYPASS)`를 유지했고, Prometheus `ModelPortRedisDegraded` 경보가 즉시 포착됨.
  - Keepalived VRRP + Nginx 패시브 헬스체크로 `edge-app-1` 중단 시 **2초 만에** `edge-app-2`로 자동 전환됨(목표 `<= 5s` 초과 달성).
  - W14 표준 1초 `curl` 내부 VIP 프로브(`scripts/verify_s1_curl_probe.sh`, `model-ops-1 → 192.168.10.100`)로 Prometheus 5xx 메트릭에 잡히지 않는 `curl 000` 연결 실패 구간을 정확히 실측함.
  - PostgreSQL 백업·복원(`RPO 2s / RTO 2s`)과 덤프 변조 차단(`exit 2`)까지 실환경에서 100% 검증함.
- **아쉬운 점 (잔여 SPOF 및 레드팀 보완 사항 명시)**:
  - 학생 쿼터(`6 vCPU / 12 GiB`) 제약으로 PostgreSQL(`data-core-1`)은 단일 노드 구성이며, DB 장애 시 Fail-Closed(`503`)로 무제한 과금은 차단하지만 Patroni 기반 자동 승격은 상용 확장 로드맵(7장)으로 분리함.
  - Solid Cloud 2.0 단일 Source NAT IP는 외부 `443`을 `edge-app-1`에만 정적 포워딩할 수 있으므로 Keepalived VIP(`.100`) `2초` 자동 전환은 내부망 기준 실측이며, 외부 경로는 `443`/`8443`으로 분리함(상용 전환 시 ALB/NLB 대체, `docs/ADR.md` ADR-004).
  - **레드팀 후속 강화(코드 반영 완료)**: ① Keepalived `chk_modelport`가 로컬 Nginx와 로컬 Gateway(`127.0.0.1:8000/healthz`)를 모두 점검하도록 보강, ② `run_solidcloud_all.sh`의 S1 장애 주입이 `docker-compose.edge.yml` 전체(Nginx + Gateway)를 중지하도록 보강, ③ `deploy_to_vms.sh`에 `/etc/cron.d/modelport-backup`(15분 주기 설계 RPO `<= 15분`, 카나리 실측 `2초`) 자동 설치 추가.

---

## 5. 개선 전후 정량 비교

| 지표 | 개선 전 (단일 Edge · 폴백 없음) | 개선 후 (이중화 VIP · sLLM 폴백 · 서킷브레이커) | 개선 효과 |
|---|---:|---:|---:|
| 노드 중단 시 감지 → 완화 (`curl 000 → 200`) | 수동 복구 전까지 전면 중단 | **`2초`** (`t+8s` → `t+10s`, 44/45 `200 OK`) | 목표 `<= 5s` 대비 **60% 단축** |
| `mock-frontier 503` 구간 요청 성공률 | `0%` (전량 `502/503`) | **`100%`** (`sllm` 자동 폴백, 단가 `$0.000237 → $0.0000212`) | 업무 중단 0건 + 비용 91% 절감 |
| Redis 중단 시 응답 상태 · 지연 | `~7.6s` 지연(기본 재시도) | **`200 OK` (`Cache: BYPASS`)**, 로컬 Fail-Fast `<= 0.25s` | 캐시 장애 시 무중단 유지 |
| DB 장애 시 미청구 모델 호출 건수 | — | **`0건`** (Fail-Closed `503`) | 예산 초과 원천 차단 |
| DB 백업·복원 정합성 (W14) | 수동 복원 | **설계 크론 RPO `<= 15m` / 카나리 실측 RPO `2s` · RTO `2s`** · 해시 3/3 `OK` · 변조 **`exit 2`** | 7,100행 무손실 검증 |

---

## 6. 후속 조치 (Action Items)

| 우선순위 | 조치 항목 | 담당 · 기한 · 완료 기준 | 상태 |
|---|---|---|---|
| **P0** | Keepalived 이중 헬스체크(`chk_modelport`) + Nginx `proxy_next_upstream` + sLLM 1회 폴백 운영 고정 | 운영자 · 완료 · 내부 VIP 전환 `<= 5s`, 폴백 `200 OK` | **완료 (실측 `2s`)** |
| **P1** | PostgreSQL 정기 백업(`backup.sh`)·15분 크론 및 복원(`restore.sh`) RPO/RTO + 변조 차단 검증 | 운영자 · 완료 · 체크섬 + 해시 100% 일치 + 변조 `exit 2` | **완료 (카나리 `RPO 2s / RTO 2s`)** |
| **P2** | 차기 실환경 재실측 시 k6 피크 중 동시 장애(채팅 `>= 99%`)·단일 Edge 대조군 측정 & 상용 Patroni 이중화 | 운영자 · 상용/차기 배포 · DB 자동 페일오버 `RTO <= 30s` | 로드맵 (`docs/REPORT.md` 7장) |

---

## 7. 증빙 자료 목록
- `evidence/s1_curl_probe.log` — 내부 VIP(`192.168.10.100`) 1초 `curl` 프로브 원본 로그 (`t+8s HTTP 000` → `t+10s HTTP 200`, `measured_mitigation_seconds=2s`)
- `evidence/s1_app_redis_drill.log` — `mock-frontier` `force_503=true` 폴백(`200`, `sllm`) 및 Redis 중단(`200`, `BYPASS`) 원본 응답 헤더
- `evidence/grafana_ax_portal_overview.png` · `evidence/grafana_ax_portal_infra.png` — Grafana AX 포털 가용성 `100.00%`, 노드별 LB 분산, `frontier force_503` 스파이크, `redis errors (bypass)` 캡처
- `evidence/s1_backup_restore.log` — PostgreSQL 백업·복원 `RPO=2s / RTO=2s`, 3개 테이블 SHA-256 해시 일치, 변조 `exit 2` 로그
- `evidence/prometheus_alerts_snapshot.txt` — `ModelPortRedisDegraded: firing` 실시간 알림 상태 스냅샷
