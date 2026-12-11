# 시나리오 S1 포스트모템 — 동시 2중 장애(Edge · 업스트림) + 분리 드릴(Redis · PostgreSQL Primary) 대응

> **작성 규격**: W14 공식 7섹션 포스트모템 + 원인 3분류(트리거 · 잠재 · 증폭)  
> **제출 기준 구성**: Solid Cloud 2.0 **5-VM HA** (`8 vCPU / 16 GiB`, `NAT 10.0.1.105`, Edge `Medium×2` · Data `Small×2` PG16 Primary/Standby · Ops `Medium×1`)  
> **실측 일시**: **2026-12-09 13:21:14 ~ 13:26:48 UTC (2026-12-09 22:21:14 ~ 22:26:48 KST)** · Solid Cloud 2.0 5-VM 실환경 완료 *(※ 직전 v1 4-VM 순차 드릴 원본은 `evidence/4vm_baseline_archive/s1_*`에 별도 보존)*

---

## 1. 사건 요약 (Summary)
- **일시 (UTC / KST)**: `2026-12-09T13:21:14Z ~ 13:26:48Z` (`2026-12-09 22:21:14 ~ 22:26:48 KST`)
- **대상 서비스**: ModelPort Lite AI Gateway (`POST /v1/chat/completions`, 내부 Keepalived VIP `192.168.10.100`, PostgreSQL 16 Primary `.20` → Hot Standby `.21`)
- **장애 유형 (Before/After 대조 + 동시 복합 장애 + 파괴적 DB 페일오버)**:
  1. **S1a 개선 전 대조군 (`evidence/s1_before_single_edge.log`)**: 단일 Edge 직접 경로(`https://192.168.10.10/healthz`)에서 `edge-app-1` 전체 스택(`docker-compose.edge.yml` + `keepalived`) 중단 → 수동 재기동까지 **20초(`t+6s~t+25s`, 19/28회 `HTTP 000`) 전면 불능** 실측.
  2. **S1b 개선 후 동시 복합 장애 (`evidence/s1_simultaneous_drill.log`, `s1_simultaneous_k6.json`, `s1_curl_probe.log`)**: `20 VU` 실시간 `/v1/chat/completions` 부하(`905` 요청)가 흐르는 **동시 진행 상태**에서 `edge-app-1` 전체 스택(`nginx + gateway + keepalived`) 중단과 `mock-frontier force_503=true` 주입을 동시에 실행.
  3. **S1c Redis 캐시 단독 장애 (`evidence/s1_simultaneous_drill.log`)**: `data-core-1` Redis 컨테이너 중단 시 `HTTP/2 200` + `X-ModelPort-Cache: BYPASS` 무중단 우회 실측.
  4. **S1d PostgreSQL 16 Primary 파괴적 중단 → Standby 승격 → 무재기동 자동 쓰기 복구 (`evidence/pg_replication_failover.log`)**: `data-core-1` PostgreSQL만 단독 중단(Redis 생존 분리 드릴) → Gateway Fail-Closed `HTTP 503` 확인 → `data-core-2` `SELECT pg_promote(true, 60)` (`4s`) → **게이트웨이 컨테이너 재기동·`.env` 수정 없이** `psycopg 3`(`PG_HOST=192.168.10.20,192.168.10.21`, `target_session_attrs=read-write`) 자동 Primary 재탐색으로 **`12초` 만에 양쪽 Edge 쓰기 복구 (`5/5` 사전 카나리 무손실)**.
- **사용자 영향 (관측 계층·성공률 투명 분리)**:
  - **내부 VIP `/healthz` 1초 프로브 (`model-ops-1 → 192.168.10.100`)**: `edge-app-1` 전체 중단·복구 전 구간 **`55/55 HTTP 200 (0건 실패)`** (`ip -4 addr` 기준 VIP `.100` 소유권 `edge-app-1 → edge-app-2 → edge-app-1` 전환 실측).
  - **동시 20-VU 실시간 채팅(`/v1/chat/completions`)**: 총 `905`건 중 **`881/905 (97.35%) HTTP 200`**, **HTTP `5xx` 0건 · HTTP `429` 0건** *(전체 비-200 실패율 `2.65%` = `24/905`건은 서버 HTTP 5xx가 아니라 `13:22:15Z` VIP Failover 순간 `read: connection reset by peer` 및 `13:22:58~59Z` 선점형 Failback 순간 reset + `request timeout` 1건으로 발생한 진행 중 HTTP/2 TCP/TLS 세션 절단이며, 이로 인해 k6 `http_req_failed` 및 `checks` 임계값은 **`FAIL`** 판정됨)*, **`396`건 `frontier → sllm` 자동 폴백 성공**, **성공 응답(`expected_response:true`) `p95 = 434.03ms` (`PASS` < 500ms)** / 전체 요청 `p95 = 438.55ms`. *(※ S1b의 **동시 장애는 Edge+업스트림 2종**이며, S1c Redis 중단 및 S1d PG16 Primary 중단은 독립 분리 드릴로 실측함.)*
  - **서비스 가용성 SLI vs 30일 SLO 판정 구분**: 본 S1 드릴은 의도적 복합 장애 주입 시험이며, **30일 누적 가용성 목표 `99.5%`(에러버짓 216분 = 12,960초)의 실제 월간 달성 여부는 30일 운영 데이터가 없는 실습 환경이므로 미측정**으로 분리 표기한다. (단, 110초 정상 부하 구간에서는 `0/3,556`건 오류 및 Grafana 5m/15m/6h 번레이트 `0x` 유지.)

---

## 2. 타임라인 (초 단위 Solid Cloud 5-VM 실측 기록)

| 시각 (UTC / KST) | 경과 | 구분 | 이벤트 및 관측 근거 (`evidence/s1_*` · `pg_replication_failover.log`) |
|---|---:|---|---|
| `13:21:14Z` (`22:21:14`) | `T-48s` | Before 대조 개시 | `edge-app-1` 직접 경로(`https://192.168.10.10/healthz`) 1초 프로브 개시 → `13:21:20Z~39Z` 중단 구간 **19/28회 연속 `HTTP 000` (전면 중단 `20초`)**, `13:21:40Z` 수동 재기동 후 복구 (`s1_before_single_edge.log`) |
| `13:22:02Z` (`22:22:02`) | `T+00s` | After 동시 드릴 개시 | VIP `.100` 소유자=`edge-app-1` 확인 → `model-ops-1`에서 1초 `/healthz` 프로브(`13:22:04Z`) + `20 VU` 실시간 채팅 부하(`k6 MODE=s1_drill`, `55s`) 동시 개시 |
| `13:22:14Z` (`22:22:14`) | `T+12s` | 동시 복합 장애 주입 | `edge-app-1` 전체(`docker-compose.edge.yml` + `keepalived`) 중단 **동시에** `mock-frontier force_503=true` 주입 |
| `13:22:15Z` (`22:22:15`) | `T+13s` | VRRP 전환 · 폴백 | VIP `.100` 즉시 `edge-app-2` 승격(`/healthz` `000` 0건). 진행 중 TCP 소켓 12건 reset 후 신규 연결 전량 `edge-app-2` + `sllm` 폴백 `200 OK` (`X-ModelPort-Fallback: true`, `cost=$0.0000492`, 총 `396`건 폴백) |
| `13:22:48Z` (`22:22:48`) | `T+46s` | 장애 복구 · 선점 복귀 | `mock-frontier force_503=false` 해제 및 `edge-app-1` 재기동 → `13:22:58~59Z` 선점형(preemptive) VIP 복귀 시 잔여 in-flight TCP 소켓 소수 reset 포착 → `13:23:00Z` 프로브 **`55/55 HTTP 200`** 종료 |
| `13:23:18Z` (`22:23:18`) | `T+76s` | Redis 단독 장애 | `data-core-1` Redis 중지 → 채팅 호출 **`HTTP/2 200` + `X-ModelPort-Cache: BYPASS`** 확인 후 Redis 재기동 |
| `13:26:23Z~28Z` | `T+261s` | W14 백업·복원 검증 | `backup.sh` 스냅샷(`modelport-20261209T132623Z.sql.gz`, `audit_logs 31,059행`) → `T0=13:26:26Z` → `restore.sh`(`T1=13:26:28Z`): **카나리 RPO `3초` · DB 복원 RTO `2초`** · 5개 테이블 해시 `OK` · 6B 변조 **`exit 2`** (`s1_backup_restore.log`) |
| `13:26:29Z~31Z` | `T+267s` | PG16 카나리 · 복제 확인 | `data-core-1`에 카나리 5행 커밋 → `pg_stat_replication`: `192.168.10.21 | streaming | async | sent=flush=replay=0/5964678 | replay_lag_bytes=0`, Standby 확인 `t|5` |
| `13:26:34Z` (`22:26:34`) | `T0(DB)` | PG16 Primary 중단 | `data-core-1` PostgreSQL 컨테이너만 단독 중단(Redis 생존 유지) → VIP 채팅 호출 **Fail-Closed `HTTP 503`** 확인(무과금 호출 0건) |
| `13:26:38Z` (`22:26:38`) | `T1(+4s)` | Standby 승격 완료 | `data-core-2`에서 `SELECT pg_promote(true, 60)` 실행 → `pg_is_in_recovery=f` (**DB 승격 `4초`**) |
| `13:26:46Z~48Z` | `T2(+12s)` | 무재기동 자동 쓰기 복구 | **게이트웨이 재기동·`.env` 수정 없이** `psycopg 3` 자동 Primary 재탐색 성공 → `13:26:46Z` 첫 쓰기 **`HTTP 200` (종단 간 쓰기 RTO `12초`)** → `edge-app-1(:443)` & `edge-app-2(:8443)` 모두 `data-core-2`에 신규 감사 행(`id=31093, 31094, 31095`) 기록 + **사전 카나리 `5/5` 무손실(`acknowledged_writes_lost_in_trial=0`)** 확인 (`pg_replication_failover.log`) |

---

## 3. 근본 원인 분석 — 5 Whys 인과 사슬 및 3분류 (Trigger · Latent · Amplifying)

### 3.1 5 Whys 원인 사슬 (W14 공식 포스트모템 규격)
1. **왜 개선 전 단일 Edge 중단 시 20초(`19/28회`) 동안 전면 `HTTP 000` 장애가 발생했나?** → 단일 `edge-app-1` 호스트가 멈추자 클라이언트가 우회할 대체 진입점과 백엔드가 없었다.
2. **왜 Edge를 2대로 늘렸는데도 동시 20-VU 부하 중 `24/905건(2.65%)`의 비-200 실패가 남았나?** → HTTP `5xx` 오류는 0건이었지만, Keepalived L3 VIP(`.100`) 이동 순간(`13:22:15Z`)과 `edge-app-1` 복구 후 선점형(preemptive) 회수 순간(`13:22:58Z`)에 기존에 열려 있던 TCP/TLS 소켓이 `connection reset by peer`로 끊겼다.
3. **왜 `mock-frontier` `503` 장애가 동시에 겹쳤는데도 채팅 요청의 97.35%(`881/905건`)가 정상 완료되었나?** → 게이트웨이 5단계에서 업스트림 `503`/타임아웃 감지 시 경량 `sllm`으로 1회 자동 폴백(`396건`)하고 폴백 응답은 캐시에 적재하지 않도록 격리했기 때문이다.
4. **왜 Redis 중단 시에는 서비스가 `200 OK`로 계속 동작했고, PostgreSQL Primary 중단 시에는 `503`으로 차단되었다가 `12초` 만에 복구되었나?** → 캐시는 성능 최적화 계층이라 5초 서킷브레이커로 `BYPASS` 우회한 반면, 예산·인증 원장인 PostgreSQL은 무과금·키 우회를 막기 위해 Fail-Closed(`503`)로 잠그고 `data-core-2` Hot Standby 승격(`4초`) 직후 `psycopg 3` `target_session_attrs=read-write`가 재기동 없이 새 Primary를 자동 탐색했기 때문이다.
5. **왜 앱 컨테이너 재시작 연쇄 장애가 발생하지 않았나?** → `/healthz`(프로세스 생존)에서 외부 DB·Redis 의존성 검사를 분리해(`/readyz`에만 배치), 하위 캐시·DB 순단이 Keepalived나 컨테이너 헬스체크 연쇄 다운으로 번지지 않게 설계했기 때문이다.

### 3.2 기여 요인 3분류

| 원인 분류 | 분석 내용 |
|---|---|
| **트리거 원인 (Trigger)** | ① `edge-app-1` 전체 스택 중단, ② `mock-frontier` `force_503=true` 동시 주입, ③ `data-core-1` Redis 중단, ④ `data-core-1` PostgreSQL 16 Primary 단독 중단 |
| **잠재 원인 (Latent)** | ① 개선 전 단일 Edge에서는 장애 시 우회 경로가 없어 20초 전면 중단(`HTTP 000`) 발생. ② Keepalived 기본 선점(preempt) 모드에서는 `edge-app-1` 복구 직후 VIP가 되돌아가며 진행 중 HTTP/2 연결을 한 번 더 끊는 잠재 요인이 존재. ③ `/healthz`에 외부 의존성(Redis/DB)이 묶여 있으면 캐시 장애만으로 정상 Edge까지 연쇄 다운될 위험 존재. ④ 비동기 스트리밍 복제(`async`)와 수동 `pg_promote()`는 자동 승격(Patroni) 미도입 상태에서 네트워크 단절 시 최근 미복제 커밋 손실 가능성을 내포. |
| **증폭 원인 (Amplifying)** | 고부하 구간에서 `redis-py` 기본 재시도(요청당 `~7.6s` 지연)가 겹치면 워커 풀이 고갈되어 전체 `p95`와 `5xx`가 폭증함 *(사례 #3에서 `Retry(NoBackoff(), 0)` + 5초 서킷브레이커로 사전 교정)*; 또한 `psycopg` 단일 호스트 연결 문자열을 썼다면 Standby 승격 후에도 전 Edge를 수동 재기동할 때까지 `503` 장애가 증폭됨 *(멀티호스트 `target_session_attrs=read-write`로 12초 무재기동 해소)*. |

---

## 3.3 조치 내용과 Terraform · 인프라 설계 변경 내역 (`diff`)

단일 Edge·단일 DB 구조의 단일 장애점(SPOF)을 제거하기 위해 Terraform(`terraform/variables.tf`, `terraform/main.tf`, `terraform/templates/cloud-init.tftpl`)과 게이트웨이 DB 연결 문자열을 아래와 같이 변경해 5-VM HA 구성을 배포했다.

```diff
# terraform/variables.tf & terraform/main.tf (단일 DB · Small Edge -> 5-VM Edge Medium×2 + PG16 Primary/Standby×2)
 variable "edge_offering" {
   type    = string
-  default = "small"   # 1 vCPU / 2 GiB
+  default = "medium"  # 2 vCPU / 4 GiB (고부하 TLS·L7 처리 여유 확보)
 }

 module "edge_app" {
   source        = "./modules/vm"
-  instance_count = 1
+  instance_count = 2  # edge-app-1(.10 MASTER) + edge-app-2(.11 BACKUP), Keepalived VIP .100 공유
   offering_id   = local.offering_map[var.edge_offering]
 }

 module "data_core" {
   source        = "./modules/vm"
-  instance_count = 1  # data-core-1(.20) 단일 PostgreSQL 16
+  instance_count = 2  # data-core-1(.20 Primary) + data-core-2(.21 Async Streaming Hot Standby)
   private_ips   = [var.data_ip, var.data_standby_ip]
 }

# docker-compose.edge.yml (게이트웨이 무재기동 Primary 자동 탐색)
-PG_HOST: "192.168.10.20"
+PG_HOST: "192.168.10.20,192.168.10.21" # psycopg 3 target_session_attrs=read-write 적용
```

---

## 4. 잘된 점과 아쉬운 점 (What Went Well / What Went Poorly)
- **잘된 점**:
  - **Before vs After 정량 대조 확보**: 단일 Edge 중단 시 `20초` 전면 `HTTP 000`(`s1_before_single_edge.log`) 대비, 5-VM HA 동시 2중 장애에서 `/healthz` **`55/55 HTTP 200`**, 실시간 채팅 **`881/905 (97.35%) HTTP 200`**, **HTTP `5xx` 0건**, **`396`건 `sllm` 자동 폴백** 및 성공 응답 `p95 434.03ms`(전체 `438.55ms`)를 동시 실증함.
  - **PostgreSQL 16 Primary→Standby 무재기동 자동 쓰기 복구 실증**: `data-core-2` Hot Standby(`replay_lag_bytes=0`)를 `4초` 만에 승격하고, 게이트웨이 재기동 없이 `psycopg 3` `target_session_attrs=read-write`로 **`12초` 만에 양쪽 Edge 쓰기 정상화 및 5/5 카나리 무손실**을 원시 로그로 증명함.
  - **`/healthz` vs `/readyz` 분리 & Fail-Closed/BYPASS 비대칭 설계**: Redis 중단 시 `BYPASS 200`으로 무중단 유지한 반면, PG Primary 중단 시에는 `503` Fail-Closed로 미청구 과금·키 우회를 **0건**으로 완벽 봉쇄함.
  - **W14 백업·복원 대규모 행 검증**: `31,059`행 감사 원장 백업·복원(`RPO 3s / RTO 2s`, 5/5 테이블 SHA-256 `OK`, 6B 변조 `exit 2`)을 실환경에서 재검증함.
- **아쉬운 점 (정직한 잔여 한계 및 개선 포인트)**:
  - **VRRP 전환 시 in-flight TCP/TLS 24건(`2.65%`) 절단 및 선점형 Failback 재절단**: Keepalived는 L3 VIP 이동이므로 전환 순간 기존 소켓(`13:22:15Z`)과 `edge-app-1` 복구 시 선점형 복귀 순간(`13:22:58~59Z`)에 진행 중 TCP 연결이 끊겨 `connection reset by peer`가 발생함. 상용/차기 개선에서는 Keepalived **`nopreempt`** 옵션 적용 + 클라이언트 Idempotency-Key 자동 재시도(또는 상용 L7 ALB)로 전환 절단을 최소화해야 함.
  - **PostgreSQL 비동기 복제(`async`) + 수동 `pg_promote()` 한계**: 본 시험에서는 `replay_lag_bytes=0` 상태에서 `5/5` 확인된 쓰기 손실 `0건`을 실증했으나, 비동기 복제는 Primary 커널 패닉·디스크 급사 시 마지막 미전송 WAL 손실 가능성을 완전히 배제하지 못함(상용 확장 시 Patroni + etcd 자동 승격 및 `synchronous_commit` 트레이드오프 검토).
  - **Redis 7 단일 노드(`data-core-1`) 및 `model-ops-1` 단일 관측 노드**: 학생 8 vCPU 쿼터 한도 내에서 Redis는 `BYPASS` 무중단 우회로, `model-ops-1`은 실험/관측 호스트로 단일 유지했으며, 상용 전환 시 Redis Sentinel/Cluster 및 관측 이중화가 필요함.
  - **Solid Cloud 외부 `443` 단일 포워딩 제약**: CloudStack 학생 쿼터 Source NAT IP(`10.0.1.105`)는 외부 `443`을 `edge-app-1`에만 정적 포워딩하므로 Keepalived VIP(`.100`) 전환은 내부망 기준 실측이며, 외부 경로는 `443`/`8443` 분리 포워딩으로 대응함(`docs/ADR.md` ADR-004).

---

## 5. 개선 전후 정량 비교

| 지표 | 개선 전 (단일 Edge · 폴백/복제 없음) | 개선 후 (5-VM HA · 동시 복합 장애 + PG16 Standby 실측) | 검증 근거 |
|---|---:|---:|---|
| Edge 중단 시 `/healthz` 연결 가용성 | **`19/28 HTTP 000` (`20초` 전면 중단)** | **`55/55 HTTP 200` (실패 0건, VIP `.100` 자동 전환)** | `s1_before_single_edge.log` vs `s1_curl_probe.log` |
| 동시 20-VU 채팅 + Edge 중단 + `frontier 503` | *미실측 (단일 Edge `/healthz` 20s 전면 `HTTP 000` 실측 기반 설계 대조; 폴백 미구현 시 `502`)* | **`881/905 (97.35%) HTTP 200`**, **`5xx 0건`**, **`396`건 `sllm` 폴백**, 성공 `p95 434.03ms` (전체 `438.55ms`, k6 `failed/checks FAIL`, 24건 VRRP TCP reset) | `s1_simultaneous_drill.log` · `s1_simultaneous_k6.json` |
| Redis 중단 시 응답 상태 · 지연 | 로컬 닫힌 포트 기본 재시도 **`~7.6s`** | **`HTTP/2 200` (`Cache: BYPASS`)**, 로컬 Fail-Fast `<= 0.25s` | `s1_simultaneous_drill.log` · `test_cache.py` |
| PG16 Primary 중단 시 미청구 호출 & 쓰기 복구 RTO | 단일 DB 시 `pg_dump` 복원까지 쓰기 중단 | 중단 중 **Fail-Closed `503` (미청구 0건)** → `pg_promote` **`4초`** → **무재기동 자동 쓰기 RTO `12초`** (`5/5` 카나리 무손실) | `evidence/pg_replication_failover.log` |
| W14 `pg_dump` 백업·복원 정합성 | 수동 복원 | **설계 크론 RPO `<= 15m` / 카나리 실측 `RPO 3s · RTO 2s`** · `31,059`행 5/5 테이블 해시 `OK` · 변조 **`exit 2`** | `evidence/s1_backup_restore.log` |

---

## 6. 후속 조치 (Action Items)

| 우선순위 | 조치 항목 | 담당 · 기한 · 완료 기준 | 상태 |
|---|---|---|---|
| **P0** | Keepalived 이중 헬스체크(`chk_modelport`) + Nginx `proxy_next_upstream` + `sllm` 1회 자동 폴백 운영 고정 | 운영자 · 완료 · VIP `/healthz` 무중단 + 동시 부하 `5xx 0건` | **완료 (`55/55` · `396` 폴백 실측)** |
| **P0** | PostgreSQL 16 Streaming Replication(`data-core-2`) + `psycopg 3` `target_session_attrs=read-write` 무재기동 페일오버 검증 | 운영자 · 완료 · 승격 `<= 10s`, 무재기동 쓰기 복구 `<= 30s`, 카나리 무손실 | **완료 (`4s` 승격 · `12s` 쓰기 RTO · `5/5`)** |
| **P1** | W14 `backup.sh`/`restore.sh` 15분 크론 자동 설치 + 5테이블 해시·변조 `exit 2` 검증 | 운영자 · 완료 · `RTO <= 5m`, 해시 100% 일치, 변조 `exit 2` | **완료 (`31,059`행 · `RPO 3s / RTO 2s`)** |
| **P2** | Keepalived `nopreempt` 전환(선점형 Failback TCP reset 제거) + 상용 Patroni/etcd 자동 승격 & Redis Sentinel·ALB 도입 | 운영자 · 상용 전환 시 · Failback reset 0건, DB 자동 승격 `RTO <= 30s` | 로드맵 (`docs/REPORT.md` 7장) |

---

## 7. 증빙 자료 목록
- `evidence/s1_before_single_edge.log` — 개선 전 단일 Edge(`192.168.10.10`) 중단 실측 (`19/28 HTTP 000`, `20초` 전면 중단)
- `evidence/s1_curl_probe.log` — 개선 후 내부 VIP(`192.168.10.100`) 1초 프로브 (`55/55 HTTP 200`, 실패 0건)
- `evidence/s1_simultaneous_drill.log` · `evidence/s1_simultaneous_k6.json` — 동시 20-VU 채팅 + `edge-app-1` 전체 중단 + `mock-frontier 503` + 분리 Redis `BYPASS` 원본 로그 (`881/905 HTTP 200`, `0 5xx`, `396` 폴백, 성공 `p95 434.03ms` / 전체 `438.55ms`, k6 `failed/checks FAIL`)
- `evidence/pg_replication_failover.log` — PG16 Primary 중단 → Fail-Closed `503` → `pg_promote(true, 60)` `4s` → 무재기동 양 Edge 자동 쓰기 복구 `12s` · `5/5` 카나리 무손실 원본 로그
- `evidence/s1_backup_restore.log` — `31,059`행 백업·복원 `RPO=3s / RTO=2s`, 5개 테이블 SHA-256 해시 일치, Post-restore SELECT, 6B 변조 `exit 2`
- `evidence/grafana_ax_portal_overview.png` · `evidence/grafana_ax_portal_infra.png` — 5-VM live Grafana 29패널(5-VM CPU/RAM/Disk I/O, Burn Rate `0x`, `frontier 503` 폴백 스파이크)
- `evidence/4vm_baseline_archive/s1_*` — 직전 v1 4-VM 순차 드릴 기준선 아카이브
