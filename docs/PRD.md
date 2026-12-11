# PRD · ModelPort Lite (v2.0 — 5-VM HA 최종 제출 기준)
## 기업 AI 예산 효율화(FinOps) · PII 보안 가드레일 · 5-VM 고가용성 AX 운영 포털

| 항목 | 내용 |
|---|---|
| **문서 성격** | 제품·인프라 통합 요구사항 정의서 (Product & Infrastructure Requirements Document) |
| **대상 과목** | 단국대학교 2026학년도 2학기 「인프라 설계 및 구축」 최종 과제 (개인 과제) |
| **제출 마감** | 2026-12-14(월) 12:00 정오 (Canvas `[학번]` 폴더 zip + Public GitHub `https://github.com/Suya020504/modelport-lite`) |
| **실행 환경** | Solid Cloud 2.0 (Apache CloudStack, Zone `DKU`, 계정 가용 쿼터 `8 vCPU / 16 GiB`) |
| **최종 배치 (v2)** | **5-VM HA 3계층** (`Medium × 3 + Small × 2 = 8 vCPU / 16 GiB / 100 GiB`, Edge 2대 + PG16 Primary/Async Standby 2대 + Ops 1대), Docker Compose (`network_mode: host`) *(※ 직전 v1 4-VM `5C/10G` 기준선은 `evidence/4vm_baseline_archive/` 보존)* |
| **작성 기준** | 과제 안내서(7쪽), Solid Cloud 매뉴얼, 1~14주차 강의 전사 31편, 핵심 실습 교안 + W08 특강 자료 반영 |
| **버전 / 일자** | `v2.0` · 2026-12-09 (v1.0 `2026-12-07` 초안에서 5-VM HA 실측 반영 갱신) |

---

## 1. 제품 개요 및 포지셔닝

### 1.1 한 줄 정의
**ModelPort Lite**는 기업이 전사에 생성형 AI(상용 LLM + 사내 경량 sLLM)를 도입할 때 발생하는 **① 부서별 AI 예산 폭주(FinOps), ② 개인정보·기밀(PII) 외부 유출, ③ 서버·업스트림 모델 장애로 인한 업무 중단**을 단일 중앙 검문소(AI Gateway)와 AX 운영 포털(Grafana)로 통제하고, **그 효과를 Solid Cloud 3계층 IaC 인프라에서 정량 수치로 실증하는 AX 운영 플랫폼**이다.

### 1.2 타깃 고객과 페르소나
| 구분 | 대상 | 핵심 고민 (Pain Point) | ModelPort Lite 제공 가치 |
|---|---|---|---|
| **운영 고객** | 중견·대기업 AX/DT 추진팀, 클라우드 운영팀 | 부서별 개별 API 키 발급으로 비용 통제·보안 감사 불가 | 부서별 월 예산 한도 강제, 5섹션 29패널(34블록) Grafana AX 관제 포털, append-only 감사 원장 |
| **보안 담당자** | 정보보안·DevSecOps 담당자 | 직원이 주민번호·사내 키를 AI에 실수 입력, 키 유출 사고 | 캐시·모델 호출 전 PII 정규식 차단(원문 미저장), 즉시 키 로테이션, 망분리·Egress 통제 |
| **실사용자** | 사내 10개 부서 임직원 (가정 5,000명) | 특정 상용 AI 장애 시 업무 전면 중단, 반복 질의 응답 지연 | 서버 이중화(VIP) + `mock-frontier` 장애 시 `mock-sllm` 자동 폴백 + 캐시 초고속 응답 |

### 1.3 검증 범위와 정직한 한계 선언 (Non-Goals)
포트폴리오 및 보고서의 신뢰도를 위해 입증 범위와 비범위를 명확히 구분한다.
- **본 프로젝트가 실측으로 입증하는 범위**:
  - 합성 트래픽·모의 모델 서버 2종(`mock-frontier`, `mock-sllm`)·가정 단가표 환경에서의 **PII 패턴 차단율, 동시 요청 예산 초과 방지 불변식, Redis 프롬프트 캐시 지연/비용 절감 효과, 인프라·앱 2계층 장애 페일오버, PostgreSQL 백업·복원 RPO·RTO, Terraform `destroy → apply` 재현성**.
- **비범위 (주장하지 않는 항목)**:
  - 실제 유료 상용 LLM의 답변 품질·실제 청구 금액, ML/NER 기반 자유 자연어 PII 완전 탐지, Kubernetes/Patroni 기반 다중 리전 무중단 DB 고가용성.
- **실무 도입 관점 (vs LiteLLM 등 기존 프록시)**:
  - 본 시제품은 AI 게이트웨이의 핵심 운영 원리(PII→캐시→예산→폴백→감사)와 인프라·경제성 트레이드오프를 직접 설계·측정하기 위한 검증 모델이며, 대규모 실무 도입 시에는 검증된 게이트웨이 엔진 위에 본 프로젝트의 **FinOps 정책·SLO 지표·DevSecOps 가드레일**을 결합하는 전략을 취한다.

---

## 2. 규모 가정, 우선순위 및 설계 트레이드오프 (① 기획·요구사항 · 8점)

### 2.1 규모 가정과 산정 근거
| 항목 | 설정 수치 | 산정 근거 |
|---|---:|---|
| 전사 임직원 / 일 활성 사용자(DAU) | 5,000명 / 2,500명 (50%) | 전사 AX 도입 확산 단계 중견·대기업 가정 |
| 1인당 일 평균 AI 요청 수 | 20회/일 | 일 **50,000건**, 월(22영업일) **1,100,000건** |
| 평균 처리량 / 피크 집중(10~15배) | 평시 1.74~10 RPS / **피크 50~150 RPS** | 출근(09~10시)·보고 마감 집중 + k6 `10→30→60 VU` 단계 부하 시험 |
| 부서 내 반복 질의 비율 | **35%** | 사내 규정·공통 문서 요약·템플릿 질의 반복 가정 (민감도 0/20/35/50% 분석) |
| 모의 토큰 단가 *(가정 단가표)* | Frontier `$3.00 / 1M`, sLLM `$0.40 / 1M` | 상용 대형 모델 대비 사내 경량 모델 약 7.5배 단가 격차 모델링 (평균 1,200 tokens/req) |
| 동급 5-VM HA 클라우드 고정비 *(가정)* | **`$202 / 월`** *(v1 4-VM `$128/월` 보존)* | 상용 클라우드(NCP/AWS) `Medium×3 ($144)` + `Small×2 ($48)` + `100GB SSD ($10)` 환산 |

> **FinOps 손익분기 모델 (`scripts/analyze_finops.py`, `docs/finops_analysis.md`)**: 5,000명·월 110만 건·sLLM 오프로딩 15% 가정 시 기준 월 API 비용은 `$3,960.00`. 캐시 적중률 35%(5-VM 실측 `34.39%`) 달성 시 5-VM HA 인프라 고정비(`$202`)를 차감하고도 월 **`$1,518.62` 순절감(38.3% 절감, 임직원 1인당 월 `$0.488`, 손익분기 `5.10%`)**.

### 2.2 우선순위 1·2위 및 핵심 트레이드오프
- **1순위: 보안·규제** (PII 외부 유출 0건, 부서별 키 격리, append-only 감사 로그, Private 데이터망 분리)
- **2순위: 비용 효율 (FinOps)** (동시 요청 예산 초과 0건, Redis 프롬프트 캐시 비용 `$0` 재사용, 저비용 sLLM 티어링)
- **보조 목표: 가용성** (SLO `99.5%`, Edge/App 2대 이중화 + 업스트림 1회 폴백)

| 의사결정 축 | 선택한 방안 | 포기·양보한 것 (Trade-off) | 선택 근거 |
|---|---|---|---|
| **보안 vs 지연** | PII 검사·예산 예약을 모델 호출 전 동기 실행(Fail-Closed) | 요청당 수 ms 지연 추가, DB 장애 시 호출 차단(`503`) | 기밀 유출·무제한 과금 방지가 최우선; 지연은 Redis 캐시로 상쇄 |
| **캐시 정교함 vs 신뢰성** | 부서·모델·정책버전 기반 **정확일치 해시 캐시** | 유사 표현에 대한 시맨틱 캐시 적중 포기 | 벡터 DB 비용·오답 재사용·타 부서 정보 누출 원천 차단 |
| **PG16 비동기 복제·수동 승격 vs 동기/Patroni** | Edge 2대 이중화 + **PG16 Primary/Async Hot Standby(`data-core-1/2`) + `pg_promote()` + `psycopg 3` 무재기동 복구** | 무인 자동 승격(Patroni) 및 동기 복제 지연 비용 미도입 (비동기 한계·Redis/Ops 단일 명시) | 계정 쿼터(`8 vCPU/16 GiB`, OPA `<=5 VMs`) 내에서 쓰기 지연 없이 `4s` 승격·`12s` 무재기동 쓰기 복구 실증 |
| **오케스트레이션 vs 재현성** | **Terraform(CloudStack) + Docker Compose(`host`)** | Kubernetes 오토스케일링(HPA) 제외 | 안내서상 K8s는 선택; 5-VM에서 `ufw` 망분리 + 선언적 IaC 재현성 극대화 |

---

## 3. 기능 요구사항 (Functional Requirements)

| ID | 기능명 | 상세 요구사항 (수락 기준) | 구현·검증 매핑 |
|---|---|---|---|
| **FR-01** | 부서 API 키 인증 | `X-API-Key`를 SHA-256 해시로 대조(원문 키 DB 미저장). 무효·비활성 키는 본문 검증 전 즉시 `401` 반환. DB 불가 시 `503`. | `app/gateway/main.py`, `test_auth_runs_before_body_validation` |
| **FR-02** | PII 정규식 가드레일 | 캐시 조회보다 먼저 실행. 주민번호·전화·이메일·카드·더미키(`sk-`/`AKIA`/`mp_*`) + NFKC·zero-width 우회 탐지 시 `422` 차단. **원문 프롬프트는 DB·Redis·로그 어디에도 미저장**(`{dept, pii_type, ts}`만 기록). | `app/gateway/pii.py`, `test_pii.py`, `test_4_pii_blocked_422_and_never_stored` |
| **FR-03** | 부서 격리 Redis 프롬프트 캐시 | 키 `mp:v1:{dept}:{model}:{policy_ver}:{sha256(norm_prompt)}`, TTL 600초. 적중 시 `X-ModelPort-Cache: HIT`, 모의 비용 `$0`. 타 부서 동일 질문은 `MISS`. Redis 장애 시 5초 서킷브레이커로 즉시 우회(`200`, 0.25s 이하). | `app/gateway/cache.py`, `test_cache.py`, `test_7_redis_down_graceful_degradation` |
| **FR-04** | 동시성 안전 예산 예약·정산 | `SELECT ... FOR UPDATE`(SQLite 테스트는 `BEGIN IMMEDIATE`)로 모델 호출 전 최대 토큰 비용 선점. 초과 시 `429` 차단. 동시 20스레드 요청에서도 불변식 `spent + reserved <= monthly_budget_usd` 100% 보장. `budget_never_overspent` DB CHECK 제약 병행. | `app/gateway/store.py`, `sql/init.sql`, `test_5b_store_reservation_is_atomic_under_20_threads` |
| **FR-05** | 모의 AI 호출 & 자동 폴백 | 기본 `mock-frontier`(1.5s 타임아웃) 호출. `503`/5xx/타임아웃 시 `mock-sllm`으로 1회 자동 폴백(`fallback=true`, 폴백 응답은 캐시 저장 금지). 양쪽 실패 시 예약금 즉시 해제 후 `502`. | `app/gateway/upstream.py`, `app/mock_llm/main.py`, `test_6*_fallback*` |
| **FR-06** | 관리자 운영·키 로테이션 API | `X-Admin-Key` 인증 필수. `GET /admin/summary`(부서별 예산·캐시·PII·폴백 요약), `POST /admin/keys/{dept}/rotate`(유출 키 즉시 폐기·신규 키 발급 — S4 대응), `POST /admin/upstream-fault`(런타임 장애 주입). | `app/gateway/main.py`, `test_8_key_rotation_old_401_new_200` |
| **FR-07** | 경량 테스트 콘솔 & AX 운영 포털 | `GET /` 단일 HTML 콘솔(해시 CSP, 6가지 시나리오 및 운영 인사이트 3축 체험) + **Grafana 5섹션 29패널(34블록) AX 운영 포털**(`config/grafana/dashboards/modelport-ax-portal.json`). | `console.html`, `modelport-ax-portal.json` |
| **FR-08** | 백업·복원 자동화 (W14 표준) | `scripts/backup.sh`(`pg_dump`→`.sql.gz`/`.sha256`/`.meta` + 테이블별 행 수·내용 해시) & `scripts/restore.sh`(체크섬 선검증→복원→정합성 대조→`T0/T1/RPO/RTO` 출력, 변조 시 `exit 2`). | `scripts/backup.sh`, `scripts/restore.sh` |

---

## 4. 인프라·보안·비기능 요구사항 (② 20점 · ③ 12점 · ⑤ 10점)

### 4.1 Solid Cloud 5-VM HA 3계층 아키텍처 (`8 vCPU / 16 GiB / 100 GiB`)
| VM | 오퍼링 | 고정 사설 IP | 역할 & 실행 스택 | `ufw` 인바운드 허용 (동-서 유일 방화벽) |
|---|---|---|---|-|
| `edge-app-1` | `Medium` (2C/4G) | `192.168.10.10` | Nginx(TLS·LB) + Keepalived `MASTER`(110) + Gateway #1 + `node_exporter` | `22`(VPN/SNAT/VR), `80/443`, `8000`(`edge`·`ops`), `9100`(`ops`), VRRP(`112`) |
| `edge-app-2` | `Medium` (2C/4G) | `192.168.10.11` | Nginx(TLS·LB) + Keepalived `BACKUP`(100) + Gateway #2 + `node_exporter` | `22`(VPN/SNAT/VR), `80/443`, `8000`(`edge`·`ops`), `9100`(`ops`), VRRP(`112`) |
| `data-core-1` | `Small` (1C/2G) | `192.168.10.20` | PostgreSQL 16 Primary + Redis 7 + Exporters + 15분 백업 크론 | `22`(VPN/SNAT/VR), `5432`(`edge-1/2`·`data-core-2`·`ops`), `6379`(`edge-1/2`·`ops`), `9100/9187/9121`(`ops`) |
| `data-core-2` | `Small` (1C/2G) | `192.168.10.21` | PostgreSQL 16 Async Hot Standby (`pg_basebackup -Fp -Xs -R`) + Exporters | `22`(VPN/SNAT/VR), `5432`(`edge-1/2`·`data-core-1`·`ops`), `9100/9187`(`ops`) |
| `model-ops-1` | `Medium` (2C/4G) | `192.168.10.30` | `mock-frontier`(:8001) + `mock-sllm`(:8002) + Prometheus(:9090, 13타깃) + Grafana(:3000, 29패널) + k6 | `22`(VPN/SNAT/VR), `3000`(VPN/SNAT/VR), `8001/8002`(`edge-1/2`만), `9090`(서브넷) |

- **수업 검증 Solid Cloud 제약 100% 반영**:
  - `cloudstack/cloudstack ~> 0.5.0`, `DefaultIsolatedNetworkOfferingWithSourceNatService` 격리망(고정 사설 IP), `expunge = true`(쿼터 즉시 회수), `data.cloudstack_ipaddress.source_nat` 우회 조회.
  - `securitygroupsenabled = false` 대응: 5-VM Compose에 **`network_mode: host`**를 적용해 Docker가 `ufw`를 우회하지 못하도록 차단.
  - SSH 하드닝: `/etc/ssh/sshd_config.d/00-modelport-hardening.conf`로 OpenSSH first-match-wins 원칙에 따라 `50-cloud-init.conf`보다 우선 적용 (`sshd -T` 검증).
  - 헬스체크 분리: `/healthz`에 DB/Redis 의존성을 제거해 캐시 장애가 VIP/앱 연쇄 다운으로 번지지 않도록 방지(`/readyz` 별도 분리).

### 4.2 보안·DevSecOps 요구사항 (SEC-01 ~ SEC-06)
| ID | 요구사항 | 구현 및 자동 검증 게이트 |
|---|---|---|
| **SEC-01** | 최소 권한 DB·컨테이너 | 앱 전용 DB 롤 `modelport_app`은 `audit_logs` `INSERT/SELECT`만 허용(append-only). 앱 컨테이너는 `USER 10001:10001`, `read_only`, `cap_drop: ALL`, `no-new-privileges`. |
| **SEC-02** | 경계 최소 개방 & TLS | VR 방화벽은 VPN CIDR(`10.8.0.0/24`)만 허용, `5432/6379` 외부 포워딩 원천 금지, Egress는 `80/443/53/ICMP`만 허용, Nginx TLS 1.2/1.3 종료. |
| **SEC-03** | Terraform 정적 분석 | `terraform fmt -check`, `terraform validate`, `tflint`, `trivy config terraform/` + `trivy config app/` (misconfig 0). |
| **SEC-04** | Policy as Code (OPA) | `policy/terraform.rego` 5규칙(SSH `0.0.0.0/0` 차단, DB/Redis 포워딩 차단, `expunge=true`, 디스크≤40GB·VM≤5, Egress `all` 금지) — 정상 통과 + 위반 픽스처 차단 증빙. |
| **SEC-05** | CI 파이프라인 자동화 | `.github/workflows/ci.yml`: push/PR마다 5잡(`gitleaks` · `fmt/validate/tflint/Blocking trivy config/conftest/promtool` · `멀티스테이지 빌드+SHA+Blocking trivy image` · `pytest(80+건)` · `실 PG16 modelport_app 동시성(2건)`) 자동 실행. `apply`는 VPN PC에서 `plan` 검토 후 수동 실행. |
| **SEC-06** | 시크릿 0건 & 라이선스 | `.gitignore` + `.claude/settings.json`(`deny`로 `tfvars`/`tfstate`/`.env`/키 차단) + `gitleaks` 0건 + `THIRD_PARTY.md` 핀 버전 정리. |

---

## 5. 핵심 워크플로우 3종 (보고서 도식 기준)

### 5.1 요청 처리 흐름
```text
Client(HTTPS) → VR(443) → Keepalived VIP(.100) → Nginx LB(TLS·1차 Rate Limit)
  → Gateway(#1/#2): [1] SHA-256 키인증(401) → [2] PII 정규식 차단(422, 원문 미저장)
  → [3] Redis 캐시(HIT=$0 / 장애 시 0.25s 우회) → [4] PG FOR UPDATE 예산 예약(429 / DB장애 503)
  → [5] mock-frontier(1.5s) ─(503/타임아웃)→ mock-sllm 1회 폴백 → PG 정산·감사로그 & Redis 저장
```

### 5.2 IaC · DevSecOps 배포 흐름
```text
코드 수정(1파일 1AI) → git push → GitHub Actions CI(gitleaks · fmt · validate · tflint · trivy · conftest · pytest)
  → 사람 검토 후 VPN PC에서 `terraform plan -out=tf.plan` → `conftest test` → `terraform apply`
  → `./scripts/deploy_to_vms.sh` (5-VM 동기화 · TLS 인증서 · PG16 Primary/Standby · host Compose · Keepalived 기동)
```

### 5.3 장애·보안 시나리오 대응 흐름
```text
장애/공격 주입(k6 + VM 정지 / Mock 503 / 유출 키·PII) → Prometheus 18규칙·Grafana 경보 + 외부 1초 curl 계측
  → 분 단위 대응(VIP 전환 확인 / 키 즉시 rotate / Terraform 방화벽·OPA 강화)
  → 개선 전후 수치 대조 → W14 표준 7섹션 포스트모템(트리거·잠재·증폭 원인 3분류)
```

---

## 6. 정량 검증 및 시나리오 대응 스펙 (④ 15점 · ⑧ 20점)

### 6.1 SLI / SLO 및 정량 측정 지표 (W13·W14 공식 적용)
- **가용성 SLI/SLO**: `sum(rate(http_requests_total{status!~"5.."}[5m])) / sum(rate(http_requests_total[5m])) >= 0.995` (99.5%, 30일 허용 중단 약 3.6시간). 알림: `page`(14.4x 번레이트) / `ticket`(p95 > 0.5s, `for: 3m`).
- **지연 SLO**: 캐시 적중 `p95 <= 100ms`, 모델 경유 `p95 <= 800ms`.
- **보안 SLO**: 합성 PII 5종 패턴 차단율 `100%`, 동시 요청 예산 초과 건수 `0건`.
- **부하·병목 비교 (`tests/load/k6_load.js`, `10→30→60 VU`)**:
  - **Baseline**: App 1대 + `CACHE_ENABLED=false`
  - **Improved**: Nginx LB + App 2대 + `CACHE_ENABLED=true` (반복 35%) → `analyze_finops.py`로 RPS·p95·캐시 적중률·모의 월 절감액 산출.
- **장애 계측 (W14 표준)**: VM 정지는 HTTP 5xx가 아니라 `curl 000`(연결 실패)로 기록되므로 외부 1초 `curl` 루프로 `감지(첫 000) / 완화(마지막 000 직후 200) / 복구` 시각 계측.
- **백업·복원 (W14 표준)**: `RPO = T0 - backup_utc`(+ 유실 행 수), `RTO = T1 - T0` + 테이블 내용 해시 대조.
- **IaC 재현성 RTO (W09 표준)**: `terraform destroy -auto-approve` → `time terraform apply` + `time cloud-init status --wait`.

### 6.2 필수 재현 시나리오 2종 (S1 + S4)
1. **S1 장애 (인프라 + 앱 2계층 연쇄 장애)**:
   - 상황: k6 피크 부하 중 `edge-app-1` 중단 + `mock-frontier` 503 장애 주입 + Redis 중단.
   - 목표: VIP 전환 ≤ 5초, 앱 폴백으로 성공률 ≥ 99%, Redis 중단 시에도 `200` 응답 유지.
   - 개선·증빙: 단일/폴백 없음 vs 이중화·`vrrp_script`·`proxy_next_upstream`·sLLM 폴백 전후 비교 + 7섹션 포스트모템.
2. **S4 보안사고 (유출 키 악용 + PII 유출 시도 + Egress 통제)**:
   - 상황: `tests/load/s4_attack.js`로 마케팅팀 유출 더미 키 + 더미 주민번호/카드/키 프롬프트 대량 전송 + 비인가 아웃바운드 시도.
   - 목표: Grafana 경보 탐지 ≤ 3분, `/admin/keys/mkt/rotate`로 키 폐기·교체 ≤ 5분(구 키 즉시 `401`), PII 유출 `0건`.
   - 개선·증빙: Terraform Egress 방화벽 엄격화 + OPA `R5` 정책 차단 증빙 + 전후 차단율 비교 + 7섹션 포스트모템.

---

## 7. 채점표 100점 (+2점) 추적 매트릭스

| 채점 항목 | 배점 | 현재 준비 상태 | 남은 실측·마무리 작업 |
|---|---:|---|---|
| ① 기획·요구사항 | 8 | ✅ PRD · 규모 가정 · 트레이드오프 완료 | `REPORT.md` 1장 반영 |
| ② 인프라 설계 | 20 | ✅ 5-VM HA 설계(직전 4-VM 기준선 보존) · `network.tf` · `ufw` · 4종 구조도 완료 | 다이어그램 SVG 삽입 |
| ③ 구축·재현성 | 12 | ✅ Terraform 모듈·변수분리·앱 구현 완료 | **Solid Cloud `apply` + `destroy→apply` 시간 실측** |
| ④ 검증·수치 | 15 | ✅ k6·`backup/restore.sh`·`analyze_finops.py` 준비 완료 | **Solid Cloud 실측(k6·장애·SLO·RPO/RTO) 및 캡처** |
| ⑤ 보안·DevSecOps | 10 | ✅ `gitleaks`/`trivy`/`promtool`/`nginx -t` 통과, OPA·CI 완성 | GitHub Push 후 **CI 녹색 통과 + OPA 위반 차단 캡처** |
| ⑥ AI 활용 | 8 | ✅ `SPEC`·`CLAUDE`·`.claude/settings.json`·**오류 교정 4건** 완료 | 실배포 중 추가 오류 시 `ai-log.md` 보강 |
| ⑦ 창의·상용화 | 7 | ✅ FinOps 민감도 분석·5만명 확장 로드맵 완료 | 실측 캐시율 대입 최종 차트 생성 |
| ⑧ 시나리오 대응 | 20 | ✅ S1·S4 스크립트·포스트모템 7섹션 규격 준비 완료 | **Solid Cloud S1·S4 실재현 타임라인·포스트모템 작성** |
| **가산점: GitHub 공개** | +2 | ✅ 합성 데이터·`gitleaks` 0건 검증 | 최종 검증 후 Public 저장소 공개 및 README 링크 |

---

## 8. 6일 실행 마일스톤 (Wave 2 ~ 제출)
- **Step 1 (12/7 밤 ~ 12/9)**: PC에 Terraform 설치 → GitHub Public 레포 연결 & CI 5잡 통과 확인 → Solid Cloud `terraform apply`로 1차 4-VM 및 최종 5-VM HA(`8C/16G`, PG16 Primary/Standby) 프로비저닝 + `deploy_to_vms.sh` 서비스 기동 완료
- **Step 2 (12/9)**: 네이버클라우드 인턴 서류 제출 우선 + Grafana 대시보드·Keepalived VIP 동작 확인
- **Step 3 (12/10~11)**: k6 개선 전후 부하 테스트 + S1(장애) · S4(보안사고) 실재현 + `backup.sh`/`restore.sh` RPO·RTO 실측 + 모든 캡처 마스킹 확보
- **Step 4 (12/12)**: `destroy → apply` 재생성 RTO 실측 + `analyze_finops.py` 최종 수치 반영 + `docs/REPORT.md` & `REPORT.pdf` 완성 + `gitleaks` 최종 0건 확인
- **Step 5 (12/13 ~ 12/14 10:00)**: Canvas 규칙대로 **`[학번]` 폴더** 압축 zip 제작 · 제3자 관점 최종 검수 · 정오 마감 전 조기 제출
