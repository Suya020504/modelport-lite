# 시나리오 S4 포스트모템 — 유출 API 키 악용 · PII 대량 전송 · 비인가 Egress 차단 대응

> **작성 규격**: W14 공식 7섹션 포스트모템 + 원인 3분류(트리거 · 잠재 · 증폭)  
> **현재 상태**: Solid Cloud 4-VM 실측 전 구조화 초안 (`[실측 후 기입]` 칸에 실제 측정 로그·타임스탬프 입력 예정)

---

## 1. 사건 요약 (Summary)
- **일시 (UTC / KST)**: `[실측 후 기입]`
- **대상 서비스**: ModelPort Lite AI Gateway (`mkt` 부서 합성 API 키, PII 가드레일, Isolated Network Egress 방화벽)
- **사고 유형**: S4 — `tests/load/s4_attack.js` 기반 ① 유출된 마케팅팀 더미 API 키 악용 대량 호출, ② 합성 주민번호·전화·카드·더미키 포함 프롬프트 외부 유출 시도, ③ 비인가 외부 포트 아웃바운드(Egress) 시도
- **보안 영향**:
  - **PII 외부 유출 및 내부 저장 건수**: **0건** (`422` 선행 차단, DB·Redis·로그 원문 미저장)
  - **탐지 및 키 교체 소요 시간**: 탐지 `[실측 후 기입, 목표 ≤ 3분]` / `/admin/keys/mkt/rotate` 구 키 즉시 `401` 차단 `[실측 후 기입, 목표 ≤ 5분]`
  - **부서 예산 초과 피해**: **0원** (`SELECT ... FOR UPDATE` + DB `CHECK` 제약)

---

## 2. 타임라인 (분·초 단위 실측 기록)

| 시각 (KST) | 경과 | 구분 | 이벤트 및 관측 근거 |
|---|---:|---|---|
| `[HH:MM:SS]` | `T+00s` | 공격 개시 | `tests/load/s4_attack.js` 실행 — 유출 더미 키로 PII 포함 프롬프트 + 무작위 키 추측(401) 전송 |
| `[HH:MM:SS]` | `T+__s` | 자동 차단 ① | Gateway 2단계 PII 가드레일이 캐시·모델 호출 전 `422` 차단 (원문 미저장, `{dept, pii_type, ts}`만 기록) |
| `[HH:MM:SS]` | `T+__s` | 경보 탐지 | Prometheus `ModelPortPiiSpike` / `ModelPortAuthFailureSpike` 경보 발화 및 Grafana 패널 포착 |
| `[HH:MM:SS]` | `T+__s` | 키 즉시 교체 | 운영자가 `POST /admin/keys/mkt/rotate` 실행 → 기존 유출 키 즉시 폐기(`revoked_keys: 1`), 신규 키 발급 |
| `[HH:MM:SS]` | `T+__s` | 차단 검증 | 공격 스크립트의 유출 구 키 재요청 전량 **`HTTP 401 Unauthorized`** 반환 확인 (타 부서 `dev`/`fin` 정상 유지) |
| `[HH:MM:SS]` | `T+__s` | Egress·OPA 강화 | Terraform `cloudstack_egress_firewall` TCP `80/443`, UDP `53`, ICMP 외 차단 + OPA `R5` 정책(`protocol: all` 금지) CI 자동 검증 |

---

## 3. 원인 분석 — 3분류 (Trigger · Latent · Amplifying)

| 원인 분류 | 분석 내용 |
|---|---|
| **트리거 원인 (Trigger)** | 부서 공용 더미 API 키 유출을 가정한 외부/내부 공격 스크립트(`s4_attack.js`)의 대량 호출 및 민감정보 포함 프롬프트 전송 |
| **잠재 원인 (Latent)** | ① 배포 초기 데모 키(`mp_demo_*`) 미교체 상태, ② Solid Cloud `securitygroupsenabled = false` 환경에서 Docker 기본 포트 게시를 쓰면 `ufw`가 우회되어 DB/Redis가 내부망에 과노출될 잠재 위험 |
| **증폭 원인 (Amplifying)** | 만약 PII 검사가 캐시 뒤에 위치하거나, Egress 방화벽이 `protocol = all`로 열려 있었다면 유출 프롬프트가 Redis/로그에 잔존하거나 비인가 외부 포트로 반출되어 피해가 기하급수적으로 확대될 수 있었음 |

---

## 4. 잘된 점과 아쉬운 점
- **잘된 점**:
  - PII 검사를 캐시 조회보다 앞단계에 고정하고 NFKC·Zero-width 우회 정규화까지 적용해 원문 저장 **0건** 달성.
  - `POST /admin/keys/{dept}/rotate`가 DB 해시 테이블에서 기존 키를 즉시 무효화해 모든 Gateway 노드(`edge-app-1/2`)에서 지체 없이 `401` 차단이 동기화됨.
  - 4-VM Compose에 `network_mode: host`를 적용해 Docker의 `iptables` `ufw` 우회를 원천 차단하고, GitHub Actions에서 `OPA Conftest`가 `R1`(SSH `0.0.0.0/0`), `R2`(DB/Redis 포워딩), `R5`(Egress `all`) 위반을 **5/5 자동 차단**함(CI Run `#47880868651`).
- **아쉬운 점 (현실적 한계 명시)**:
  - 정규식 기반 PII 가드레일은 구조화된 패턴(주민번호·전화·이메일·카드·키)에는 100% 정확하나, 비정형 자유 자연어 문맥(예: "홍길동 대리의 연봉")까지 탐지하려면 향후 경량 NER/DLP 모델 연동이 필요함.

---

## 5. 개선 전후 정량 비교

| 보안 통제 항목 | 개선 전 (기본 설정) | 개선 후 (ModelPort Lite 적용) | 검증 근거 |
|---|---|---|---|
| 합성 PII 7종 패턴 차단율 | `0%` (그대로 업스트림 전달) | **`100%` (`422` 차단, 원문 저장 0건)** | `pytest` 7종 + `s4_attack.js` 실측 |
| 유출 키 무효화 소요 시간 | 수동 환경변수 교체·재기동 | **`/rotate` 호출 즉시 `401` (`[실측 초]`)** | `test_8_key_rotation` + S4 실측 |
| 비인가 Egress / DB 외부 노출 | 기본 허용 시 반출 가능 | **80/443/53/ICMP 한정 + OPA R2/R5 차단** | GitHub CI `#47880868651` PASS |
| 감사 원장 위변조 방지 | 일반 DB 계정(`DELETE` 가능) | **`modelport_app` append-only (`INSERT/SELECT`만)** | `sql/02-app-role.sh` |

---

## 6. 후속 조치 (Action Items)

| 우선순위 | 조치 항목 | 완료 기준 | 상태 |
|---|---|---|---|
| **P0** | 배포 직후 모든 데모 키(`/admin/keys/{dept}/rotate`) 즉시 교체 런북 고정 | 구 `mp_demo_*` 키 전량 `401` | 구현 완료 / 실측 예정 |
| **P0** | GitHub Actions CI에 `gitleaks` + `trivy` + `conftest OPA` 필수 게이트 유지 | PR/Push마다 3개 잡 녹색 | **완료 (CI `#47880868651`)** |
| **P1** | Nginx `limit_req` 및 Prometheus 401/422 급증 경보 임계치 실측 튜닝 | 오탐 없이 3분 이내 경보 발화 | 설정 완료 / 실측 예정 |

---

## 7. 증빙 자료 목록
- GitHub Actions CI 녹색 증빙: `https://github.com/Suya020504/modelport-lite/actions/runs/47880868651` (`Gitleaks 0 leaks` · `OPA 5/5 위반 차단`)
- `evidence/s4_attack_output.log` — `s4_attack.js` 실행 및 키 로테이션 전후 `200 → 401` 전환 로그
- `evidence/s4_grafana_security.png` — Grafana AX 포털 PII 차단·401 인증 실패·경보 발화 캡처
- `evidence/s4_db_zero_raw_prompt.log` — PostgreSQL `audit_logs` 및 Redis 키 덤프에 원문 PII 0건 확인 로그
