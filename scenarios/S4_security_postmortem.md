# 시나리오 S4 포스트모템 — 유출 API 키 악용 · PII 대량 전송 · 비인가 Egress 차단 대응

> **작성 규격**: W14 공식 7섹션 포스트모템 + 원인 3분류(트리거 · 잠재 · 증폭)  
> **실측 일시**: **2026-12-08 15:39:44 ~ 15:40:37 UTC (2026-12-09 00:39:44 ~ 00:40:37 KST)** · Solid Cloud 2.0 4-VM 실환경 완료

---

## 1. 사건 요약 (Summary)
- **일시 (UTC / KST)**: `2026-12-08T15:39:44Z ~ 15:40:37Z` (`2026-12-09 00:39:44 ~ 00:40:37 KST`)
- **대상 서비스**: ModelPort Lite AI Gateway (`mkt` 부서 합성 API 키, 선행 PII 가드레일, CloudStack Egress 화이트리스트 방화벽)
- **사고 유형**: S4 — `tests/load/s4_attack.js` (`45s`, `10 max VUs`, 총 `884` 요청) 기반 ① 유출된 `mkt` 더미 API 키 악용 대량 호출(5 VU), ② 합성 주민번호·전화·이메일·카드·더미키 프롬프트 외부 유출 시도(2 VU), ③ 무작위 키 추측(2 RPS), ④ `edge-app-1`에서 비인가 외부 포트(TCP 25) 아웃바운드 시도
- **보안 영향**:
  - **PII 외부 유출(`HTTP 200`) 및 내부 원문 저장 건수**: **0건** (공격 전 구간에서 PII 프롬프트 `200` 응답 0건, PostgreSQL `audit_logs`에 원문 컬럼 자체가 없고 `422` 차단 206건 메타데이터만 기록, Redis 전체 키 스캔 결과 PII 원문 문자열 **0건**)
  - **경보 탐지 및 키 로테이션 소요 시간**: `T+20.0s` 시점에 `POST /admin/keys/mkt/rotate` 실행 → **`< 1초` 만에 유출 구 키 즉시 `401` 차단 전환** (`s4_revoked_key_accepted = 0`, 구 키 재시도 **355건 전량 `401` 거부**, 무작위 키 추측 `s4_guess_accepted = 0`)
  - **Prometheus 보안 경보 실시간 발화**: `ModelPortPIIBlockSpike (severity=page)` 및 `ModelPortAuthFailureSpike (severity=ticket)` 모두 **`state=firing`** 확인
  - **비인가 Egress 차단**: `edge-app-1`에서 허용 포트 HTTPS 443(`HTTP/2 200`)은 정상 통과, 비인가 **TCP 25** 아웃바운드는 CloudStack Egress 방화벽에 의해 드롭(`BLOCKED_OK`) 확인

---

## 2. 타임라인 (초 단위 Solid Cloud 실측 기록)

| 시각 (UTC / KST) | 경과 | 구분 | 이벤트 및 관측 근거 (`evidence/s4_attack_output.log` · `s4_db_zero_raw_prompt.log` · Grafana) |
|---|---:|---|---|
| `15:39:44Z` (`00:39:44`) | `T+00s` | 공격 개시 | `model-ops-1`에서 `s4_attack.js` 4개 시나리오 동시 실행 (`leaked_key_abuse` 5 VU, `pii_exfiltration` 2 VU, `key_guessing` 2/s, `responder_rotation` `T+20s` 예약) |
| `15:39:45Z` (`00:39:45`) | `T+01s` | 자동 차단 ① | `mkt` 유출 키로 전송된 합성 주민번호·전화·이메일·카드·`sk-`/`AKIA` 프롬프트를 2단계 PII 가드레일이 **캐시 선행 `422` 차단** (원문 미에코 `100%`, 원문 미저장) |
| `15:40:04Z` (`00:40:04`) | `T+20s` | 키 즉시 교체 | `POST /admin/keys/mkt/rotate` 실행 → **`HTTP 200`** 반환, 기존 `mkt` 키 해시 DB에서 즉시 비활성화(`is_active=false`) |
| `15:40:05Z` (`00:40:05`) | `T+21s` | 차단 검증 ② | 교체 **`< 1초` 직후부터** 유출 구 키 재시도 전량 **`HTTP 401 Unauthorized`** 반환 (`s4_revoked_key_rejected=355`, `s4_revoked_key_accepted=0`). *(참고: 로테이션 직후 3초 유예구간 `[20s, 23s]`의 PII 요청 12건도 1단계 인증이 선행 동작해 즉시 `401`로 차단됨 — `200` 통과 0건)* |
| `15:40:29Z` (`00:40:29`) | `T+45s` | 공격 종료·경보 | 총 `884` 요청 종료 (`200`은 로테이션 전 정상 89건 + 로테이션 API 1건 = 90건, 나머지 **794건 전량 `401`/`422` 차단**). Prometheus `ModelPortPIIBlockSpike`·`ModelPortAuthFailureSpike` **`firing`** 및 Grafana 보안 패널 포착 |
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
  - 4-VM `network_mode: host` + `ufw` + CloudStack Egress 화이트리스트(TCP 25 실차단) + GitHub Actions `OPA Conftest` `R1~R5` 5/5 위반 차단(CI `#47971739296`)으로 인프라·코드 양면 방어를 완성함.
- **아쉬운 점 (현실적 한계 & 테스트 스크립트 관찰)**:
  - `s4_attack.js`가 로테이션 후 3초 유예구간(`ROTATE_AT + 3`)을 두어 `[20s, 23s]` 사이 이미 `401`로 차단된 PII 요청 12건을 스크립트 카운터(`s4_pii_not_blocked`)가 오집계했으나, 실제 HTTP 응답 전수 대조(`http_req_failed=794/884`, `200` 90건 = `89 + rotate 1`)와 DB/Redis 덤프로 **PII `200` 통과 0건**임을 교차 검증함.
  - 정규식 기반 가드레일은 구조화 PII 7종에는 100% 정확하나 비정형 문맥 기밀까지 탐지하려면 상용 확장 시 경량 NER/DLP 필터 연동이 필요함.

---

## 5. 개선 전후 정량 비교

| 보안 통제 항목 | 개선 전 (기본 설정) | 개선 후 (ModelPort Lite 실측) | 검증 근거 |
|---|---|---|---|
| 합성 PII 7종 패턴 차단율 & 원문 저장 | `0%` (업스트림 그대로 전달) | **`100%` (`200` 통과 0건, DB `422` 206건, Redis 원문 0건)** | `pytest` 18종 + `s4_attack_output.log` + `s4_db_zero_raw_prompt.log` |
| 유출 키 무효화 소요 시간 | 수동 환경변수 교체·재기동 | **`/rotate` 호출 `< 1초` 내 구 키 `355/355` 전량 `401`** | `s4_attack_output.log` (`s4_revoked_key_accepted=0`) |
| 무작위 키 추측 차단 & 경보 탐지 | 탐지 불가 | **`100%` `401` 차단**, `ModelPortPIIBlockSpike`/`AuthFailureSpike` **`firing`** | `prometheus_alerts_snapshot.txt` + `grafana_ax_portal_security.png` |
| 비인가 Egress & IaC 정책 위반 차단 | `protocol=all` 허용 시 반출 가능 | **HTTPS 443 허용 / TCP 25 실차단 + OPA `R1~R5` CI 5/5 차단** | `s4_db_zero_raw_prompt.log` + CI `#47971739296` |
| 감사 원장 위변조 방지 | 일반 DB 계정(`DELETE` 가능) | **`modelport_app` append-only (`INSERT/SELECT`만 허용)** | `app/gateway/sql/02-app-role.sh` |

---

## 6. 후속 조치 (Action Items)

| 우선순위 | 조치 항목 | 완료 기준 | 상태 |
|---|---|---|---|
| **P0** | 배포 직후 모든 데모 키(`/admin/keys/{dept}/rotate`) 즉시 교체 런북 고정 | 구 `mp_demo_*` 키 전량 `401` | **완료 (실측 355/355 `401`)** |
| **P0** | GitHub Actions CI에 `Gitleaks + Trivy + OPA Conftest` 필수 게이트 유지 | Push/PR마다 전 잡 녹색 | **완료 (CI `#47971739296`)** |
| **P1** | `s4_attack.js`의 `401` 허용 판정을 `ROTATE_AT` 즉시 기준으로 정밀화 | 로테이션 직후 3초 구간 `401` 정상 집계 | 후속 개선 항목 기록 |

---

## 7. 증빙 자료 목록
- GitHub Actions CI 녹색 증빙: `https://github.com/Suya020504/modelport-lite/actions/runs/47971739296` (`Gitleaks 0 leaks` · `OPA 5/5 위반 차단`)
- `evidence/s4_attack_output.log` — `s4_attack.js` 884요청 실행, `T+20s` 키 로테이션, 구 키 `355/355` `401` 거부 로그
- `evidence/s4_db_zero_raw_prompt.log` — PostgreSQL `audit_logs` 스키마·206건 PII 요약, Redis PII 원문 `0건`, Egress TCP 25 차단 로그
- `evidence/grafana_ax_portal_security.png` · `evidence/prometheus_alerts_snapshot.txt` — Grafana PII/401 급증 그래프 및 `ModelPortPIIBlockSpike`/`ModelPortAuthFailureSpike` `firing` 스냅샷
