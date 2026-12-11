# 시나리오 S4 포스트모템 — 유출 API 키 악용 · PII 대량 전송 · 경보 상태 전이 · 비인가 Egress 차단 대응

> **작성 규격**: W14 공식 7섹션 포스트모템 + 원인 3분류(트리거 · 잠재 · 증폭)  
> **제출 기준 구성**: Solid Cloud 2.0 **5-VM HA** (`8 vCPU / 16 GiB`, `NAT 10.0.1.105`, Luhn+소수점 배제 수정 반영본)  
> **실측 일시**: **2026-12-09 13:23:35 ~ 13:25:52 UTC (2026-12-09 22:23:35 ~ 22:25:52 KST)** · Solid Cloud 2.0 5-VM 클린 재실측 완료 *(※ 수정 전 4-VM 1차 실측 원본은 `evidence/4vm_baseline_archive/s4_*`에 보존)*

---

## 1. 사건 요약 (Summary)
- **일시 (UTC / KST)**: `2026-12-09T13:23:35Z ~ 13:25:52Z` (`2026-12-09 22:23:35 ~ 22:25:52 KST`)
- **대상 서비스**: ModelPort Lite AI Gateway (`mkt` 부서 합성 API 키, 캐시 선행 PII 가드레일, Prometheus 21규칙, CloudStack Egress 화이트리스트 방화벽)
- **사고 유형**: S4 — 수정 완료된 `tests/load/s4_attack.js` (`DURATION=85s`, `ROTATE_AT=20s`, `10 max VUs`, 총 `1,677` 요청) 기반 ① 유출된 `mkt` 더미 키 악용 대량 호출(5 VU), ② 합성 주민번호·전화·이메일·Luhn 카드·더미키 프롬프트 외부 유출 시도(2 VU), ③ 무작위 키 추측(2 RPS), ④ Prometheus `/api/v1/alerts` 3초 폴링(`inactive → pending → firing` 상태 전이 추적), ⑤ `edge-app-1` 비인가 외부 포트(TCP 25) 아웃바운드 차단 검증.
- **보안 영향 (수정 후 5-VM 클린 재실측 — 체크 100.00% · 카드 오탐 0건)**:
  - **k6 보안 검증 체크**: **`1,821 / 1,821 (100.00%, 0 failed)`** 전 항목 통과 (`random key -> 401`, `PII never served`, `matched value not echoed`, `rotation 200`, `revoked key -> 401`).
  - **PII 외부 유출(`HTTP 200`) · 원문 저장 · 카드 오탐 건수**: **모두 `0건`** (`s4_pii_blocked=330`, `s4_pii_not_blocked=0`). **집계 대조 (`330` vs DB `78`)**: `s4_attack.js`(`85s`, `ROTATE_AT=20s`)의 PII 시나리오는 `[0s, 20s]` 구간에서 유효 키로 Step 2 PII 가드레일에 도달해 **`HTTP 422` `78건`**(`audit_logs` 기록: **`api_key 24 · rrn 14 · phone 14 · email 14 · card 12`** — 1차 4-VM `card 140건` 소수점 오탐 **0건** 확인)으로 차단되었고, 키 폐기 직후인 `[20s, 85s]` 구간에서는 Step 1 인증에서 즉시 **`HTTP 401` `252건`**으로 선차단되어 총 **`78 + 252 = 330건`** 모두 외부 전달(`200`) `0건`을 기록했다. 원문 미저장은 ① `audit_logs` 테이블에 프롬프트 원문 컬럼 자체 부재 + PostgreSQL `log_statement=none`, ② Redis 전체 키(`--scan` SHA-256 해시 키만 존재) 및 **전체 값(`xargs -n1 redis-cli GET | grep -cE`) 전수 스캔 결과 합성 PII 문자열 `0건`**으로 입증했다(`evidence/s4_db_zero_raw_prompt.log`).
  - **예약 키 로테이션 후 차단 전환 시간**: `T+20.0s` 시점에 스크립트 예약으로 `POST /admin/keys/mkt/rotate` 실행(`200`) → **`< 1초` 만에 양쪽 Edge(`edge-app-1/2`)에서 구 키 즉시 `401` 차단 전환** (`s4_leaked_key_ok_before_rotation=145`, **`s4_revoked_key_rejected=990`**, **`s4_revoked_key_accepted=0`**, `s4_guess_accepted=0`). *(※ 경보 수신 후 운영자 수동 폐기가 아닌 스크립트 예약 실행 기준임을 정직하게 명시한다.)*
  - **W06 Prometheus 경보 상태 전이 실측 (`evidence/s4_alert_transitions.log`)**:
    - `13:23:35Z`: `NONE / inactive`
    - `13:23:53Z`: `ModelPortPIIBlockSpike (page, dept=mkt)` & `ModelPortAuthFailureSpike (ticket)` → **`pending`** (`activeAt = 2026-12-09T13:23:51.588Z`)
    - `13:24:53Z`: `for: 1m` 지속 조건 정확히 충족 후 양쪽 경보 모두 **`firing`** 전이 확인 *(※ Alertmanager 외부 통지 미배치 — Prometheus `FIRING` 및 Grafana 시각화 범위)*
  - **포트 기반 Egress 차단**: `edge-app-1`에서 허용 포트 HTTPS 443(`HTTP/2 200`) 통과, 비인가 **TCP 25** 아웃바운드 드롭(`BLOCKED_OK`) 확인 *(※ L7 목적지 도메인 필터링은 상용 Forward Proxy/Egress Gateway 영역)*.

---

## 2. 타임라인 (초 단위 Solid Cloud 5-VM 실측 기록)

| 시각 (UTC / KST) | 경과 | 구분 | 이벤트 및 관측 근거 (`evidence/s4_attack_output.log` · `s4_alert_transitions.log` · `s4_db_zero_raw_prompt.log`) |
|---|---:|---|---|
| `13:23:35Z` (`22:23:35`) | `T+00s` | 기준선 · 공격 개시 | Prometheus 경보 폴러 `inactive` 확인 → `model-ops-1`에서 `s4_attack.js` (`85s`, `1,677` 요청) 4개 시나리오 동시 실행 |
| `13:23:36Z` (`22:23:36`) | `T+01s` | 자동 차단 ① | `mkt` 유출 키의 합성 주민번호·전화·이메일·Luhn 카드·더미키 프롬프트가 2단계 PII 가드레일에서 **캐시 선행 `422` 차단** (원문 미에코 `100%`, 원문 미저장) |
| `13:23:51Z` (`22:23:51`) | `T+16s` | 경보 `PENDING` 진입 | Prometheus 평가에서 `ModelPortPIIBlockSpike(page)` 및 `ModelPortAuthFailureSpike(ticket)` 임계 초과 → `activeAt=13:23:51.588Z`, `13:23:53Z` 폴링에서 **`pending`** 포착 |
| `13:23:55Z` (`22:23:55`) | `T+20s` | 키 즉시 교체 | 예약된 `POST /admin/keys/mkt/rotate` 실행(`HTTP 200`) → 구 `mkt` 키 해시 DB에서 즉시 비활성화(`is_active=false`) |
| `13:23:56Z` (`22:23:56`) | `T+21s` | 차단 검증 ② | 교체 **`< 1초` 직후부터** 양 Edge에서 구 키 재시도 전량 **`HTTP 401`** 거부 (**`990/990` 거부, `0` 통과**; 로테이션 직후 PII 요청도 1단계 인증 `401`로 즉시 차단) |
| `13:24:53Z` (`22:24:53`) | `T+78s` | 경보 `FIRING` 전이 | `for: 1m` 충족(`13:23:51Z + 60s`) 직후 폴링에서 `ModelPortPIIBlockSpike(page, mkt)` & `ModelPortAuthFailureSpike(ticket)` **`firing`** 전이 확인 |
| `13:25:00Z` (`22:25:00`) | `T+85s` | 공격 종료 | `1,677` 요청 종료 — **`checks 100.00% (1,821/1,821, 0 failed)`**, `s4_pii_not_blocked=0`, `s4_revoked_key_accepted=0`, `s4_guess_accepted=0` |
| `13:25:52Z` (`22:25:52`) | `T+137s` | 포렌식 · Egress 확인 | DB `audit_logs` 원문 컬럼 부재 및 `[0s,20s]` `422` `78건`(`api_key 24, rrn 14, phone 14, email 14, card 12` — 카드 오탐 0건; 나머지 `252건`은 `[20s,85s]` Step 1 `401` 선차단), Redis 전체 키+값(`GET`) 전수 스캔 PII 원문 **`0건`**, `edge-app-1` HTTPS 443 `200` vs TCP 25 **`BLOCKED_OK`** 확인 |

---

## 3. 근본 원인 분석 — 5 Whys 인과 사슬 및 3분류 (Trigger · Latent · Amplifying)

### 3.1 5 Whys 원인 사슬 (W14 공식 포스트모템 규격)
1. **왜 유출된 마케팅팀 키(`mkt`)로 `[0s, 20s]` 동안 145건의 정상 호출이 통과되었나?** → 유효한 키 해시가 폐기되기 전까지는 Step 1 인증만으로는 정상 사용자와 키 유출 공격자를 구분할 수 없기 때문이다.
2. **왜 같은 유출 키로 보낸 합성 개인정보(주민번호·연락처·카드·이메일·API 키) 330건은 단 1건도 외부 모델이나 Redis에 남지 않았나?** → Step 2 PII 정규식·Luhn 가드레일을 Step 3 Redis 캐시보다 앞에 배치하고 `audit_logs` 테이블에서 프롬프트 원문 컬럼 자체를 제거했기 때문이다.
3. **왜 초기 4-VM 1차 실험에서는 카드번호 차단 건수가 `140건`으로 과다 집계되었나?** → 부하 스크립트의 `Math.random()` 소수점 문자열(`0.1234567890123456`)이 경계 조건 없는 16자리 숫자 패턴에 걸렸기 때문이며, `(?<![\d.])` 소수점 배제와 Luhn 체크섬 검증을 적용해 5-VM 재실측에서 오탐을 `0건`(`card 12건`)으로 바로잡았다.
4. **왜 초기 Ubuntu 24.04 클라우드 이미지에서 `99-modelport-hardening.conf`만으로는 SSH 비밀번호 로그인 차단 보장이 불완전했나?** → OpenSSH는 먼저 읽힌 설정이 우선(first-match-wins)하므로 `50-cloud-init.conf`의 설정이 `99-` 파일보다 앞섰기 때문이며, 파일명을 `00-modelport-hardening.conf`로 앞당겨 5/5 VM `sshd -T`로 검증했다.
5. **왜 컨테이너 내부에서 비인가 외부 포트(TCP 25) 반출이 실패(`BLOCKED_OK`)했나?** → CloudStack 격리망 Egress 방화벽을 기본 전체 허용이 아닌 `80/443/53/ICMP` 화이트리스트로 선언하고 OPA 정책(`R5`)으로 CI에서 상시 검증했기 때문이다.

### 3.2 기여 요인 3분류

| 원인 분류 | 분석 내용 |
|---|---|
| **트리거 원인 (Trigger)** | 마케팅팀 더미 API 키(`mp_demo_mkt_...`) 유출을 가정한 `s4_attack.js`의 대량 호출, PII 포함 프롬프트 반출 시도, 무작위 키 추측 공격 |
| **잠재 원인 (Latent)** | ① 배포 직후 초기 데모 키 미교체 상태, ② Solid Cloud `securitygroupsenabled=false` 환경에서 Docker 기본 포트 게시 사용 시 `ufw`가 우회되어 DB/Redis가 내부망에 과노출될 잠재 위험, ③ 초기 무경계 `\d{16}` 정규식으로 인한 소수점 카드 오탐 및 `99-modelport-hardening.conf` OpenSSH 우선순위 위험 |
| **증폭 원인 (Amplifying)** | PII 검사가 캐시 뒤에 위치하거나 Egress 방화벽이 `protocol = all`로 개방되어 있었다면, 유출 프롬프트가 Redis/로그에 잔존하거나 비인가 외부 포트로 반출되어 피해가 확대될 수 있었음 |

---

## 3.3 조치 내용과 Terraform · 보안 하드닝 설계 변경 내역 (`diff`)

경계 방화벽, Egress 화이트리스트, 호스트 동-서 `ufw` 및 OpenSSH 우선순위 하드닝을 Terraform 코드(`terraform/network.tf`, `terraform/templates/cloud-init.tftpl`)와 OPA 정책(`policy/terraform.rego`)에 선언해 재현 가능하게 잠갔다.

```diff
# terraform/network.tf (공인 전체 개방 금지 · VPN CIDR 한정 및 Egress 포트 화이트리스트 강제)
 resource "cloudstack_firewall" "ingress_admin_web" {
-  cidr_list = ["0.0.0.0/0"]
+  cidr_list = [var.vpn_cidr, var.vpn_nat_cidr] # 10.8.0.0/24 + 10.0.0.0/24 (OPA R1/R2 검증)
   rule {
     protocol = "tcp"
     ports    = ["443", "8443", "3000", "2201-2205"] # 5432/6379 외부 포워딩 원천 배제
   }
 }

 resource "cloudstack_egress_firewall" "egress_restricted" {
-  rule { protocol = "all"  cidr_list = ["0.0.0.0/0"] }
+  rule { protocol = "tcp"  ports = ["80", "443"] cidr_list = ["192.168.10.0/24"] }
+  rule { protocol = "udp"  ports = ["53"]        cidr_list = ["192.168.10.0/24"] }
+  rule { protocol = "icmp" icmp_type = -1 icmp_code = -1 cidr_list = ["192.168.10.0/24"] }
 }

# terraform/templates/cloud-init.tftpl (OpenSSH first-match-wins 우선순위 및 VPN 전용 ufw)
-cat >/etc/ssh/sshd_config.d/99-modelport-hardening.conf <<'EOF'
+rm -f /etc/ssh/sshd_config.d/50-cloud-init.conf
+cat >/etc/ssh/sshd_config.d/00-modelport-hardening.conf <<'EOF'
 PasswordAuthentication no
 PermitRootLogin no
 EOF
-ufw allow 22/tcp
+ufw allow from 10.8.0.0/24 to any port 22 proto tcp
+ufw allow from 10.0.0.0/24 to any port 22 proto tcp
```

---

## 4. 잘된 점과 아쉬운 점
- **잘된 점**:
  - **1차 4-VM 오탐 근본원인 교정 후 5-VM 클라우드 실환경 클린 재입증 완료**: v1 4-VM 실측에서 발견한 `card 140건` 소수점 오탐을 `pii.py` Luhn + `(?<![\d.])` 및 `s4_attack.js` 영숫자 토큰으로 교정한 뒤, 5-VM 실환경에서 **`checks 100.00% (1,821/1,821)` · 카드 오탐 `0건`(`card 12건`)**으로 완전 재입증함.
  - **W06 `inactive → pending → firing` 실측 타임스탬프 확보**: 단순 최종 스냅샷을 넘어 `13:23:35Z inactive → 13:23:53Z pending (activeAt 13:23:51.588Z) → 13:24:53Z firing` 3단계 상태 전이를 원시 로그(`evidence/s4_alert_transitions.log`)로 증명함.
  - **5/5 VM `00-modelport-hardening.conf` + VPN-only `ufw` 실환경 검증**: 1차 4-VM 이후 코드로 보강한 `00-` SSH 하드닝과 VPN 한정 `ufw`가 이번 5-VM 실배포 5대 전원에 실제 적용·검증됨(`evidence/vm_hardening_ufw_sshd.log`).
  - **콘솔 HTTP 422 오류 유형 분리**: 브라우저 콘솔(`console.html`)에서도 `422`를 `error.type`별로 분리해 `pii_detected`만 PII 차단 카운터에 집계하고 `idempotency_payload_mismatch`는 "같은 요청 키에 다른 본문이 사용됨"으로 분리 표시하며, 원문 미저장 검증 문구에 합성 감사 증빙(`evidence/s4_db_zero_raw_prompt.log`)을 직접 연결함.
- **아쉬운 점 (현실적 한계 투명 명시)**:
  - **Alertmanager 외부 통지 미배치 & 예약 로테이션 한계**: Prometheus `FIRING`과 Grafana 시각화까지 실증했으나, 실제 Slack/PagerDuty 외부 발송은 Alertmanager 연동 영역이며, `T+20s` 키 로테이션은 경보 수신 기반 수동 대응이 아닌 스크립트 예약 실행임.
  - **정규식 기반 PII 탐지 경계**: 구조화 PII 5군 + 전각/제로폭/유니코드 하이픈/혼합구분자/`+82` 우회 및 출력 `redact_pii()` 마스킹은 검증 코퍼스 100% 차단하지만, 비정형 자연어 문맥 기밀(연봉·계약 조건)이나 Base64 인코딩은 상용 확장 시 Stage 2.5 한국어 NER/DLP 결합 대상임(`docs/ADR.md` ADR-005).
  - **포트 단위 Egress 한계**: CloudStack Egress 화이트리스트는 L4 포트(`80/443/53/ICMP`) 기준이므로, HTTPS 443 내부의 악성 목적지 도메인 차단은 상용 Forward Proxy/Egress Gateway 영역임.

---

## 5. 개선 전후 정량 비교

| 보안 통제 항목 | 개선 전 (기본 설정 / v1 1차 오탐) | 개선 후 (5-VM 클린 실측 + CI 5잡) | 검증 근거 |
|---|---|---|---|
| 합성 PII 차단 & 오탐 제거 | 기본 `0%` 유출 / v1 1차 `card 140건` 오탐 | **`s4_pii_blocked=330`, `200` 통과 `0건`, 카드 오탐 `0건`(`card 12건`), DB/Redis 원문 `0건`** | `s4_attack_output.log` · `s4_db_zero_raw_prompt.log` |
| 유출 키 무효화 소요 시간 | 수동 환경변수 교체·재기동 | **`/rotate` 호출 `< 1초` 내 구 키 `990/990` 전량 `401` (`s4_revoked_key_accepted=0`)** | `evidence/s4_attack_output.log` |
| 무작위 키 추측 차단 & W06 경보 전이 | 탐지 불가 | **`100%` `401` 차단**, `inactive(13:23:35Z) → pending(13:23:53Z) → firing(13:24:53Z)` 실측 | `s4_alert_transitions.log` · `grafana_ax_portal_security.png` |
| 호스트 SSH/UFW · Egress · IaC 정책 | `99-` SSH · `protocol=all` 허용 시 반출 | **5/5 VM `00-` SSH + VPN-only `ufw` 실측**, **TCP 25 `BLOCKED_OK`**, **OPA `R1~R5` CI 5/5 차단** | `vm_hardening_ufw_sshd.log` · `s4_db_zero_raw_prompt.log` · CI |
| 감사 원장 위변조 방지 | 일반 DB 계정(`DELETE` 가능) | **`modelport_app` append-only (`INSERT/SELECT`만 허용 — 실 PG16 CI `DELETE` 거부 실증)** | `app/gateway/sql/02-app-role.sh` · PG16 CI |

---

## 6. 후속 조치 (Action Items)

| 우선순위 | 조치 항목 | 담당 · 기한 · 완료 기준 | 상태 |
|---|---|---|---|
| **P0** | 배포 직후 모든 데모 키(`/admin/keys/{dept}/rotate`) 즉시 교체 런북 고정 | 운영자 · 완료 · 구 `mp_demo_*` 키 전량 `401` | **완료 (5-VM 실측 `990/990` `401`)** |
| **P0** | `pii.py` Luhn·소수점 오탐 배제 및 `s4_attack.js` 교정 후 5-VM 실환경 클린 재검증 | 운영자 · 완료 · `checks 100%`, 카드 오탐 `0건`, `pending→firing` 실측 | **완료 (`1,821/1,821` · `card 12건`)** |
| **P0** | GitHub Actions CI `Gitleaks + Blocking Trivy Config/Image + OPA 화이트리스트 + Promtool` 5잡 유지 | 운영자 · 상시 · Push/PR마다 5개 잡 전량 녹색 | **완료 (CI 5/5 GREEN)** |
| **P1** | 웹 콘솔 HTTP 422 `pii_detected` vs `idempotency_payload_mismatch` 분리 및 Playwright E2E 검증 | 운영자 · 완료 · 비-PII 422 시 PII 카운터 비증가 + 0 CSP 오류 | **완료 (`pytest 75` + Chrome E2E PASS)** |
| **P2** | 상용 전환 시 Alertmanager 외부 통지(Slack/PagerDuty) 연동 및 443 도메인 화이트리스트 Egress Proxy 도입 | 운영자 · 상용 확장 · 경보→승인→폐기 E2E 시간 계측 | 상용 로드맵 (`docs/REPORT.md` 7장) |

---

## 7. 증빙 자료 목록
- `evidence/s4_attack_output.log` — 5-VM 클린 `s4_attack.js` (`85s`, `1,677` 요청, **`checks 100.00% 1,821/1,821`**, `990/990` 구 키 `401`, `s4_pii_not_blocked=0`, `s4_revoked_key_accepted=0`)
- `evidence/s4_alert_transitions.log` — W06 Prometheus `/api/v1/alerts` 3초 폴링 `inactive → pending → firing` 상태 전이 원본 타임스탬프
- `evidence/s4_db_zero_raw_prompt.log` — PostgreSQL `audit_logs` 스키마(원문 컬럼 부재)·클린 PII 분포(`api_key 24, rrn 14, phone 14, email 14, card 12`), Redis PII 원문 `0건`, HTTPS 443 vs TCP 25 `BLOCKED_OK`
- `evidence/vm_hardening_ufw_sshd.log` — 5/5 VM `00-modelport-hardening.conf` (`sshd -T`) 및 VPN 한정 `ufw` 실측 로그
- `evidence/grafana_ax_portal_security.png` · `evidence/prometheus_alerts_snapshot.txt` — 5-VM Grafana S4 보안 패널 및 `firing` 스냅샷
- `evidence/4vm_baseline_archive/s4_*` — 1차 4-VM 실측(오탐 교정 전) 보존 아카이브
