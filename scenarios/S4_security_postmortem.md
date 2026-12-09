# 시나리오 S4 포스트모템 — 유출 API 키 악용 · PII 대량 전송 · 비인가 Egress 차단 대응

> **작성 규격**: W14 공식 7섹션 포스트모템 + 원인 3분류(트리거 · 잠재 · 증폭)  
> **실측 일시**: **2026-12-08 15:39:44 ~ 15:40:37 UTC (2026-12-09 00:39:44 ~ 00:40:37 KST)** · Solid Cloud 2.0 4-VM 실환경 완료

---

## 1. 사건 요약 (Summary)
- **일시 (UTC / KST)**: `2026-12-08T15:39:44Z ~ 15:40:37Z` (`2026-12-09 00:39:44 ~ 00:40:37 KST`)
- **대상 서비스**: ModelPort Lite AI Gateway (`mkt` 부서 합성 API 키, 선행 PII 가드레일, CloudStack Egress 화이트리스트 방화벽)
- **사고 유형**: S4 — `tests/load/s4_attack.js` (`45s`, `10 max VUs`, 총 `884` 요청) 기반 ① 유출된 `mkt` 더미 API 키 악용 대량 호출(5 VU), ② 합성 주민번호·전화·이메일·카드·더미키 프롬프트 외부 유출 시도(2 VU), ③ 무작위 키 추측(2 RPS), ④ `edge-app-1`에서 비인가 외부 포트(TCP 25) 아웃바운드 시도
- **보안 영향**:
  - **PII 외부 유출(`HTTP 200`) 및 내부 원문 저장 건수**: **0건** (공격 전 구간에서 PII 프롬프트 `200` 응답 0건, PostgreSQL `audit_logs`에 원문 컬럼 자체가 없음, Redis 전체 키 스캔 결과 PII 원문 문자열 **0건**; *(※ 최초 실측 `422` 206건 중 `card 140건`은 `Math.random()` 소수점 오탐 포함 → Luhn + `(?<![\d.])` 교정 후 회귀 테스트 오탐 0건 검증)*)
  - **예약 키 로테이션 후 차단 전환 시간**: `T+20.0s` 시점에 스크립트 예약으로 `POST /admin/keys/mkt/rotate` 실행 → **`< 1초` 만에 유출 구 키 즉시 `401` 차단 전환** (`s4_revoked_key_accepted = 0`, 구 키 재시도 **355건 전량 `401` 거부**, 무작위 키 추측 `s4_guess_accepted = 0`; *(※ 경보 수신 후 운영자 수동 폐기가 아닌 예약 실행 기준이며, 경보 `FIRING`은 `T+45s` 스냅샷으로 분리 관측)*)
  - **Prometheus 보안 경보 실시간 발화**: `ModelPortPIIBlockSpike (severity=page)` 및 `ModelPortAuthFailureSpike (severity=ticket)` 모두 **`state=firing`** 확인 *(※ Alertmanager 외부 통지 미배치 — Prometheus `FIRING` 및 Grafana 시각화 범위)*
  - **포트 기반 Egress 차단**: `edge-app-1`에서 허용 포트 HTTPS 443(`HTTP/2 200`)은 정상 통과, 비인가 **TCP 25** 아웃바운드는 CloudStack Egress 포트 화이트리스트 방화벽에 의해 드롭(`BLOCKED_OK`) 확인 *(※ L7 목적지 도메인 필터링은 상용 Forward Proxy/Egress Gateway 영역)*

---

## 2. 타임라인 (초 단위 Solid Cloud 실측 기록)

| 시각 (UTC / KST) | 경과 | 구분 | 이벤트 및 관측 근거 (`evidence/s4_attack_output.log` · `s4_db_zero_raw_prompt.log` · Grafana) |
|---|---:|---|---|
| `15:39:44Z` (`00:39:44`) | `T+00s` | 공격 개시 | `model-ops-1`에서 `s4_attack.js` 4개 시나리오 동시 실행 (`leaked_key_abuse` 5 VU, `pii_exfiltration` 2 VU, `key_guessing` 2/s, `responder_rotation` `T+20s` 예약) |
| `15:39:45Z` (`00:39:45`) | `T+01s` | 자동 차단 ① | `mkt` 유출 키로 전송된 합성 주민번호·전화·이메일·카드·`sk-`/`AKIA` 프롬프트를 2단계 PII 가드레일이 **캐시 선행 `422` 차단** (원문 미에코 `100%`, 원문 미저장) |
| `15:40:04Z` (`00:40:04`) | `T+20s` | 키 즉시 교체 | `POST /admin/keys/mkt/rotate` 실행 → **`HTTP 200`** 반환, 기존 `mkt` 키 해시 DB에서 즉시 비활성화(`is_active=false`) |
| `15:40:05Z` (`00:40:05`) | `T+21s` | 차단 검증 ② | 교체 **`< 1초` 직후부터** 유출 구 키 재시도 전량 **`HTTP 401 Unauthorized`** 반환 (`s4_revoked_key_rejected=355`, `s4_revoked_key_accepted=0`). *(참고: 로테이션 직후 3초 유예구간 `[20s, 23s]`의 PII 요청 12건도 1단계 인증이 선행 동작해 즉시 `401`로 차단됨 — `200` 통과 0건)* |
| `15:40:29Z` (`00:40:29`) | `T+45s` | 공격 종료·경보 | 총 `884` 요청 종료 (정상 대조군 `200` 89건 + 로테이션 API `200` 1건, 구 키/추측 `401`·PII `422` 분리 집계). Prometheus `ModelPortPIIBlockSpike`·`ModelPortAuthFailureSpike` **`FIRING`** 및 Grafana 보안 패널 포착 |
| `15:40:35Z` (`00:40:35`) | `T+51s` | 포렌식·Egress 확인 | `audit_logs` 스키마 원문 컬럼 부재 및 `422` 206건(`card 140, api_key 24, rrn 14, phone 14, email 14`) 확인, Redis PII 원문 **`0건`**, `edge-app-1` TCP 25 아웃바운드 차단(`BLOCKED_OK`) 확인 |

---

## 3. 원인 분석 — 3분류 (Trigger · Latent · Amplifying)

| 원인 분류 | 분석 내용 |
|---|---|
| **트리거 원인 (Trigger)** | 마케팅팀 더미 API 키(`mp_demo_mkt_...`) 유출을 가정한 `s4_attack.js`의 대량 호출, PII 포함 프롬프트 반출 시도, 무작위 키 추측 공격 |
| **잠재 원인 (Latent)** | ① 배포 직후 초기 데모 키 미교체 상태, ② Solid Cloud `securitygroupsenabled=false` 환경에서 Docker 기본 포트 게시 사용 시 `ufw`가 우회되어 DB/Redis가 내부망에 과노출될 잠재 위험 |
| **증폭 원인 (Amplifying)** | PII 검사가 캐시 뒤에 위치하거나 Egress 방화벽이 `protocol = all`로 개방되어 있었다면, 유출 프롬프트가 Redis/로그에 잔존하거나 비인가 외부 포트로 반출되어 피해가 기하급수적으로 확대될 수 있었음 |

---

## 4. 잘된 점과 아쉬운 점
- **잘된 점**:
  - PII 검사를 캐시 조회보다 앞단계에 고정하고 `audit_logs` 테이블에서 프롬프트 원문 컬럼 자체를 제거해 **DB·Redis·로그 원문 저장 0건**을 실증함.
  - `POST /admin/keys/mkt/rotate` 실행 후 **`< 1초` 내에** `edge-app-1`/`edge-app-2` 양 노드 모두에서 유출 구 키가 즉시 `401`로 차단되었고(`s4_revoked_key_accepted=0`), 타 부서(`dev`/`fin`) 서비스에는 영향이 없었음.
  - 4-VM `network_mode: host` + `ufw` + CloudStack Egress 화이트리스트(TCP 25 실차단) + GitHub Actions `OPA Conftest` 화이트리스트 `R1~R5` 5/5 위반 차단(CI `#48130467548`)으로 인프라·코드 양면 방어를 완성함.
- **아쉬운 점 (현실적 한계 & 레드팀 사후 근본원인 교정 완료)**:
  - **S4 `card 140건` 오탐 근본원인 규명 및 교정**: 실측 로그 `s4_db_zero_raw_prompt.log`의 `card 140건`은 `s4_attack.js` 정상 요청 페이로드에 포함된 `Math.random()` 16자리 소수점(`0.1234567890123456`)이 구버전 무경계 `\d{16}` 정규식에 매칭된 오탐이었음을 레드팀 감사에서 규명했다. 이를 근본 해결하기 위해 `app/gateway/pii.py`에 **Luhn 체크섬 + 소수점/연속숫자 배제(`(?<![\d.])`)**를 적용하고 `s4_attack.js`도 영숫자 토큰(`.toString(36)`)으로 수정해 단위 테스트(`test_redteam_hardening.py`)로 오탐 0건을 재검증했다.
  - **`s4_attack.js` 3초 유예구간 오집계 교정**: 로테이션 직후 `[20s, 23s]` 사이 이미 1단계 `401`로 차단된 PII 요청 12건을 스크립트가 오집계한 문제를 `ROTATE_AT` 즉시 기준으로 수정 완료했다(실측 당시에도 HTTP 전수 대조 및 DB/Redis 덤프로 PII `200` 통과 0건 검증됨).
  - **정규식 기반 PII 한계 및 양방향 보강**: 출력 응답에 우연히 PII가 포함될 경우를 대비해 `redact_pii()` 출력 마스킹을 추가했으며, 비정형 문맥 기밀은 상용 확장 시 Stage 2.5 경량 한국어 NER/DLP 결합을 `docs/ADR.md` ADR-005에 명시했다.
  - **정기 무중단 키 교체 보강**: S4 사고 대응용 즉시 폐기(`grace_seconds=0`) 외에 정기 롤아웃 시 구·신 키 공존을 위한 `grace_seconds` 옵션을 `/admin/keys/{dept}/rotate`에 추가했다.

---

## 5. 개선 전후 정량 비교

| 보안 통제 항목 | 개선 전 (기본 설정) | 개선 후 (ModelPort Lite 실측) | 검증 근거 |
|---|---|---|---|
| 합성 PII 7종 패턴 차단율 & 원문 저장 | `0%` (업스트림 그대로 전달) | **`100%` (`200` 통과 0건, DB `422` 206건, Redis 원문 0건)** | `pytest` 18종 + `s4_attack_output.log` + `s4_db_zero_raw_prompt.log` |
| 유출 키 무효화 소요 시간 | 수동 환경변수 교체·재기동 | **`/rotate` 호출 `< 1초` 내 구 키 `355/355` 전량 `401`** | `s4_attack_output.log` (`s4_revoked_key_accepted=0`) |
| 무작위 키 추측 차단 & 경보 탐지 | 탐지 불가 | **`100%` `401` 차단**, `ModelPortPIIBlockSpike`/`AuthFailureSpike` **`firing`** | `prometheus_alerts_snapshot.txt` + `grafana_ax_portal_security.png` |
| 비인가 Egress & IaC 정책 위반 차단 | `protocol=all` 허용 시 반출 가능 | **HTTPS 443 허용 / TCP 25 실차단 + OPA 화이트리스트 `R1~R5` CI 5/5 차단** | `s4_db_zero_raw_prompt.log` + CI `#48130467548` |
| 감사 원장 위변조 방지 | 일반 DB 계정(`DELETE` 가능) | **`modelport_app` append-only (`INSERT/SELECT`만 허용)** | `app/gateway/sql/02-app-role.sh` |

---

## 6. 후속 조치 (Action Items)

| 우선순위 | 조치 항목 | 담당 · 기한 · 완료 기준 | 상태 |
|---|---|---|---|
| **P0** | 배포 직후 모든 데모 키(`/admin/keys/{dept}/rotate`) 즉시 교체 런북 고정 | 운영자 · 완료 · 구 `mp_demo_*` 키 전량 `401` | **완료 (실측 355/355 `401`)** |
| **P0** | GitHub Actions CI에 `Gitleaks + Blocking Trivy Config/Image + OPA 화이트리스트 + Promtool` 5잡 유지 | 운영자 · 상시 · Push/PR마다 5개 잡 전량 녹색 | **완료 (CI 5잡 GREEN)** |
| **P1** | `pii.py` Luhn·소수점 오탐 배제 및 `s4_attack.js` `ROTATE_AT`·영숫자 페이로드 교정 | 운영자 · 완료 · 소수점 오탐 0건 + 로테이션 직후 `401` 정확 집계 | **완료 (`test_redteam_hardening.py`)** |
| **P2** | 상용 전환 시 Alertmanager 외부 통지 연동 및 443 목적지 도메인 화이트리스트 Egress Proxy 도입 | 운영자 · 상용 확장 · 경보→승인→폐기 E2E 시간 계측 | 상용 로드맵 (`docs/REPORT.md` 7장) |

---

## 7. 증빙 자료 목록
- GitHub Actions CI 녹색 증빙: `https://github.com/Suya020504/modelport-lite/actions/runs/48130467548` (`Gitleaks 0 leaks` · `Blocking Trivy` · `OPA 화이트리스트 5/5 차단` · `Promtool` · `Real PG16 Concurrency PASS`)
- `evidence/s4_attack_output.log` — `s4_attack.js` 884요청 실행, `T+20s` 키 로테이션, 구 키 `355/355` `401` 거부 로그
- `evidence/s4_db_zero_raw_prompt.log` — PostgreSQL `audit_logs` 스키마·206건 PII 요약, Redis PII 원문 `0건`, Egress TCP 25 차단 로그
- `evidence/grafana_ax_portal_security.png` · `evidence/prometheus_alerts_snapshot.txt` — Grafana PII/401 급증 그래프 및 `ModelPortPIIBlockSpike`/`ModelPortAuthFailureSpike` `firing` 스냅샷
