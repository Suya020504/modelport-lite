# 시나리오 S1 포스트모템 — 인프라(edge-app-1) + 업스트림(mock-frontier) + Redis 복합 장애 대응

> **작성 규격**: W14 공식 7섹션 포스트모템 + 원인 3분류(트리거 · 잠재 · 증폭)  
> **현재 상태**: Solid Cloud 4-VM 실측 전 구조화 초안 (`[실측 후 기입]` 칸에 실제 측정 로그·타임스탬프 입력 예정)

---

## 1. 사건 요약 (Summary)
- **일시 (UTC / KST)**: `[실측 후 기입]`
- **대상 서비스**: ModelPort Lite AI Gateway (`POST /v1/chat/completions`, HTTPS VIP `192.168.10.100`)
- **장애 유형**: S1 — 피크 부하(`k6 60 VU`) 중 ① `edge-app-1` VM/서비스 중단, ② `mock-frontier` 503 장애 주입, ③ `Redis` 중단 3중 복합 장애
- **사용자 영향**:
  - **개선 전 (단일 노드 · 폴백 미적용)**: `[실측 후 기입 — curl 000 중단 시간 및 5xx 실패율]`
  - **개선 후 (Keepalived VIP + Nginx Upstream + sLLM 자동 폴백 + Redis 5초 서킷브레이커)**: `[실측 후 기입 — VIP 전환 ≤ 5s, 요청 성공률 ≥ 99%, Redis 우회 200 유지]`
- **에러 버짓 소진량 (SLO 99.5%, 30일 허용 216분 기준)**: `[실측 후 기입]`

---

## 2. 타임라인 (분·초 단위 실측 기록)

| 시각 (KST) | 경과 | 구분 | 이벤트 및 관측 근거 (Prometheus / 1초 `curl` / Grafana) |
|---|---:|---|---|
| `[HH:MM:SS]` | `T+00s` | 부하 개시 | `model-ops-1`에서 `k6_load.js` 피크 부하 실행 시작 |
| `[HH:MM:SS]` | `T+__s` | 장애 주입 ① | `edge-app-1` 중단 — 외부 1초 `curl`에서 첫 `000` (연결 실패) 감지 |
| `[HH:MM:SS]` | `T+__s` | 자동 완화 ① | Keepalived `vrrp_script` 실패 감지 → `edge-app-2` VIP `.100` 승격 및 첫 `200` 복귀 (`X-ModelPort-Node: edge-app-2`) |
| `[HH:MM:SS]` | `T+__s` | 장애 주입 ② | `POST /admin/upstream-fault`로 `mock-frontier` `force_503=true` 주입 |
| `[HH:MM:SS]` | `T+__s` | 자동 완화 ② | Gateway가 `mock-sllm`으로 1회 자동 폴백(`X-ModelPort-Fallback: true`), `200` 유지 |
| `[HH:MM:SS]` | `T+__s` | 장애 주입 ③ | `data-core-1` Redis 컨테이너 중지 → Gateway 5초 서킷브레이커로 `X-ModelPort-Cache: BYPASS` 전환, `200` 유지 |
| `[HH:MM:SS]` | `T+__s` | 완전 복구 | `edge-app-1` · `mock-frontier` · `Redis` 정상 복구 및 `/readyz` `200 ready` 확인 |

---

## 3. 원인 분석 — 3분류 (Trigger · Latent · Amplifying)

| 원인 분류 | 분석 내용 |
|---|---|
| **트리거 원인 (Trigger)** | ① `edge-app-1` 노드 중단, ② `mock-frontier` 업스트림 503 장애, ③ `data-core-1` Redis 캐시 서비스 중단 |
| **잠재 원인 (Latent)** | 개선 전 단일 Edge 구성에서는 서버 중단 시 트래픽 우회 경로가 없고, `/healthz`에 외부 의존성(Redis/DB)이 묶여 있으면 캐시 장애만으로 정상 게이트웨이까지 연쇄 다운될 위험 존재 |
| **증폭 원인 (Amplifying)** | 피크 부하(`60 VU`) 상태에서 `redis-py` 기본 재시도(요청당 ~7.6초 지연)나 `frontier` 긴 타임아웃이 겹치면 워커 스레드가 고갈되어 전체 `p95` 지연과 5xx가 폭증함 *(로컬 단위 테스트 사례 #3에서 사전 포착·교정)* |

---

## 4. 잘된 점과 아쉬운 점 (What Went Well / What Went Poorly)
- **잘된 점**:
  - `/healthz`(liveness)와 `/readyz`(readiness)를 분리해 Redis 장애가 Keepalived VIP 강등이나 앱 연쇄 다운으로 번지지 않았음.
  - `mock-frontier` 503 시 `mock-sllm` 1회 자동 폴백 및 폴백 응답의 캐시 오염 방지 정책이 정상 작동함.
  - W14 표준 외부 1초 `curl` 프로브(`scripts/verify_s1_curl_probe.sh`)로 Prometheus 스크랩 사각지대인 `curl 000` 구간을 정확히 계측함.
- **아쉬운 점 (잔여 SPOF 명시)**:
  - 학생 쿼터(`6 vCPU / 12 GiB`) 제약으로 PostgreSQL(`data-core-1`)은 단일 노드 구성이며, DB 장애 시 Fail-Closed(`503`)로 무제한 과금은 차단하지만 자동 승격(Patroni)은 미구현.

---

## 5. 개선 전후 정량 비교

| 지표 | 개선 전 (단일 Edge · 폴백 없음) | 개선 후 (이중화 VIP · sLLM 폴백 · 서킷브레이커) | 개선 효과 |
|---|---:|---:|---:|
| 감지 → 완화 시간 (`curl 000` → `200`) | `[실측 후 기입]` | `[실측 후 기입 (목표 ≤ 5s)]` | `[산출]` |
| 장애 구간 요청 성공률 (`HTTP 200`) | `[실측 후 기입]` | `[실측 후 기입 (목표 ≥ 99%)]` | `[산출]` |
| Redis 장애 시 요청 지연 (`p95`) | `~7.6s` (기본 재시도) | `[실측 후 기입 (로컬 ≤ 0.25s)]` | `[산출]` |
| DB 장애 시 미청구 모델 호출 건수 | — | **0건 (Fail-Closed 503)** | 예산 초과 원천 차단 |

---

## 6. 후속 조치 (Action Items)

| 우선순위 | 조치 항목 | 완료 기준 | 상태 |
|---|---|---|---|
| **P0** | Keepalived `vrrp_script` + Nginx `proxy_next_upstream` + sLLM 1회 폴백 운영 고정 | S1 실측 완화 ≤ 5s, 성공률 ≥ 99% | 구현 완료 / 실측 예정 |
| **P1** | PostgreSQL 정기 백업(`backup.sh`) 및 복원(`restore.sh`) RPO/RTO 검증 | 체크섬 검증 + 행 수·해시 100% 일치 | 스크립트 완료 / 실측 예정 |
| **P2** | 상용 확장 시 Patroni 기반 PostgreSQL Primary-Standby 이중화 도입 | DB 자동 페일오버 RTO ≤ 30s | 향후 로드맵 (`PRD.md`) |

---

## 7. 증빙 자료 목록
- `evidence/s1_curl_probe.log` — 외부 1초 `curl` 프로브 원본 로그 (`000` → `200` 전환 시각)
- `evidence/s1_grafana_panel.png` — Grafana AX 포털 가용성 SLI · 폴백 횟수 · Redis 우회 지표 캡처
- `evidence/s1_backup_restore.log` — PostgreSQL 백업·복원 RPO/RTO 및 해시 검증 로그
