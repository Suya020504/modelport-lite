# AI 활용 및 검증 기록 (`ai-log.md`)

> **사전 설계 지침 & AIOps 하네스**: `SPEC.md`, `CLAUDE.md`, `AGENTS.md`, `.claude/settings.json` (`deny → ask → allow` 3단계 권한 계층으로 `terraform.tfvars`·`*.tfstate`·`.env`·개인키 접근 원천 차단)

---

## 1. 멀티 AI 역할 분담 (1파일 1AI 원칙)

| AI / 주체 | 담당 영역 | 금지 영역 |
|---|---|---|
| **Gemini** *(총괄·IaC·QA)* | 과제 안내서·9개 주차 교안 분석, `SPEC.md`·`CLAUDE.md`·`.claude/settings.json`, `terraform/`, `policy/`(OPA), `.github/workflows/ci.yml`, `scripts/analyze_finops.py`, 교차 리뷰·보고서 검수 | `app/`, `config/`, `tests/` 직접 수정 금지 |
| **Claude Opus 5.5 (Antigravity)** *(주 구현)* | `app/gateway/`, `app/mock_llm/`, `config/`(Nginx·Keepalived·Prometheus·Grafana), `docker-compose*.yml`, `scripts/backup.sh`·`restore.sh`, `tests/` | `terraform/`, `policy/`, `.github/` 수정 금지 (발견 이슈는 조율자에게 보고) |
| **Codex / GPT** *(리서치·강의정리·반박)* | 초기 3-AI 기획·현실성 심사, 31편 강의 전사본·학습가이드 작성, 동시성 예산 예약 및 과장 방지 기준 제시 | 코드 직접 수정 금지 |
| **본인** *(최종 책임·실측)* | 주제·스코프 최종 결정, Solid Cloud VPN 접속 및 실제 배포(`terraform apply/destroy`, `k6`, 장애·보안 재현, 백업/복원), 실측 수치 확인 및 문서·발표 설명 | 실제 키·개인정보 AI 대화 입력 금지 |

---

## 2. AI 결과물 검증 절차
1. **원문 교차 대조**: AI가 제안한 전략·설정을 과제 안내서 PDF 및 W03~W14 공식 실습 교안과 직접 대조.
2. **자동 테스트 & 정적 분석**: `python -m pytest -v` (**73/73** 단위·하드닝·PydanticAI HITL·GPT-6 Responses·OpenAI SSE PASS + GitHub Actions 실 PostgreSQL 16 `modelport_app` 최소권한 **2/2** PASS = **총 75건**), Blocking `trivy config` (`terraform`·`app`·`docker-compose.yml` 0 CRITICAL/HIGH) + **Docker 멀티스테이지 빌드·OCI 커밋 SHA 추적·Blocking `trivy image --ignore-unfixed`**, `gitleaks` (no leaks found), `promtool check/test rules` (**21 rules, 5 unit cases PASS**), `nginx -t` (syntax OK), `pglast` (SQL 파싱 OK), `terraform fmt/validate` + `conftest`(OPA 화이트리스트 6/6 통과 + 5/5 위반 차단).
3. **실제 운영 실측 (Solid Cloud 배포 단계)**: 4-VM 배포, `destroy → apply` RTO, k6 개선 전후, S1·S4 재현, PostgreSQL 백업/복원 RPO·RTO 실측.

---

## 3. AI가 틀렸던 사례 분석 (총 11건 포착·교정)

### 사례 #1 — Solid Cloud 콘솔 우회 오판 (기획 심사 단계, 2026-12-07)
- **맡긴 일**: D-7 일정에서 Solid Cloud Terraform VM 4대 배포가 지연될 때의 비상 대응안 검토.
- **AI(Claude Code)의 틀린 제안**: *"12/8 밤까지 Terraform이 안 되면 Solid Cloud 웹 콘솔에서 직접 VM을 생성하고, 실패 원인만 보고서에 적어라."*
- **확인 방법**: 공식 과제 안내서(`기말과제_안내서_수강생용.pdf`) 3쪽·7쪽 채점 규정 원문 대조.
- **오류 원인 & 조치**: 안내서에 *"콘솔에서 직접 만든 자원은 Terraform 배포로 인정하지 않으며, Terraform 미사용 시 ③ 구축·재현성 12점 전체를 0점 처리"*라고 명시됨. 콘솔 우회안을 즉시 폐기하고, 9주차 공식 CloudStack Provider(`~> 0.5.0`) + `expunge = true` 규격을 선행 확보해 100% Terraform 배포로 고정함.

### 사례 #2 — `cloud-init.tftpl` 내 UFW 문법 오류 및 Keepalived 스크립트 계정 누락 (교차 코드 리뷰, 2026-12-07)
- **맡긴 일**: Gemini가 Solid Cloud 동-서 방화벽(`securitygroupsenabled=false`)용 `terraform/templates/cloud-init.tftpl` 작성.
- **AI(Gemini)의 틀린 코드**: `ufw allow from ${subnet_cidr} to any port 80/tcp` 및 `443/tcp`로 작성했고, `keepalived`의 `vrrp_script` 실행 계정(`keepalived_script`) 생성을 누락함.
- **확인 방법**: Opus 5.5가 `config/keepalived/keepalived.conf.tmpl`과 `cloud-init.tftpl`을 교차 검토하는 과정에서 포착.
- **오류 원인 & 조치**: UFW에서 `from <CIDR> to any port <N>` 구문을 쓸 때는 `80/tcp`가 아닌 **`port 80 proto tcp`**가 정식 문법이며, `set -euo pipefail`로 인해 부팅 시 방화벽 스크립트가 중단될 치명적 버그였음. `port 80 proto tcp`·`port 443 proto tcp`로 수정하고 `useradd -r -s /usr/sbin/nologin keepalived_script`를 추가함.

### 사례 #3 — `redis-py` 8.x 기본 재시도로 인한 Redis 장애 시 7.6초 지연 (구현·단위 테스트, 2026-12-07)
- **맡긴 일**: Redis 중단 시 캐시를 우회해 빠르게 200 응답을 유지하는 Graceful Degradation 구현.
- **AI의 초기 구현 오류**: `redis-py` 기본 클라이언트 설정을 그대로 쓰자 Redis 연결 거부 시 내부 재시도 루프가 돌아 요청당 약 **7.6초** 지연 발생(SLO `p95 ≤ 0.8s` 붕괴).
- **확인 방법**: 실제 닫힌 포트에 연결하는 `test_real_redis_client_fails_fast_when_redis_is_down` 테스트로 실측.
- **조치**: `socket_connect_timeout`/`socket_timeout` 단축 + 재시도 비활성화 + 5초 서킷브레이커를 적용해 장애 우회 시간을 **0.25초 이하**로 단축함.

### 사례 #4 — 동시성 테스트 플래키 단정 & Gitleaks 메트릭 문구 오탐 (보안·테스트 검증, 2026-12-07)
- **맡긴 일**: 20개 동시 요청 예산 초과 방지 테스트와 Gitleaks 시크릿 스캔 실행.
- **AI의 오류**: ① SQLite busy 대기로 성공 건수가 실행마다 달라지는 불안정한 개수 단정 작성, ② Prometheus 메트릭 help 문구의 키 패턴 예시가 `gitleaks`의 `generic-api-key` 규칙에 오탐 유발.
- **확인 방법**: `pytest` 반복 실행 및 `gitleaks 8.30.1` 디렉터리 스캔 직접 실행.
- **조치**: ① 동시성 테스트를 **불변식(`spent + reserved <= monthly_budget_usd`) 검증 + 20스레드 Barrier 결정적 테스트**로 재설계, ② 메트릭 help 문구를 정리하고 테스트용 가짜 키 문자열을 런타임 조립 방식으로 변경해 `gitleaks` **0 findings** 달성.

### 사례 #5 — GitHub Actions `trivy-action` 삭제된 구버전 태그 핀 오류 (CI 실전 실행, 2026-12-08)
- **맡긴 일**: `.github/workflows/ci.yml`에 Terraform IaC 정적 보안 스캔(`trivy-action`) 워크플로 작성.
- **AI의 오류**: AI가 학습 기억에 의존해 `aquasecurity/trivy-action@0.28.0` 태그를 지정했으나, 업스트림 저장소에서 구버전 무접두사 태그가 제거되어 GitHub Actions `Set up job` 단계에서 즉시 실패함.
- **확인 방법**: Public 저장소 푸시 직후 `gh run watch`로 실제 CI 실행 로그 확인 + `gh api repos/aquasecurity/trivy-action/releases`로 현행 릴리스 태그 직접 조회.
- **조치**: 실존하는 공식 릴리스 태그 `aquasecurity/trivy-action@v0.35.0`으로 교체하고 재푸시해 전 잡 녹색 통과를 확인함.

### 사례 #6 — Solid Cloud `cloudstack_egress_firewall` 소스 CIDR(`0.0.0.0/0`) 및 VR 생성 경합 오류 (실배포, 2026-12-08)
- **맡긴 일**: `terraform/network.tf`에 S4 보안 기준용 아웃바운드 화이트리스트(`80/443/53/ICMP`) Egress 방화벽 작성.
- **AI의 오류**: AWS Security Group 관성으로 `cidr_list = ["0.0.0.0/0"]`를 넣고, 첫 VM 생성(Virtual Router 구현) 전에 네트워크 직후 병렬 생성되도록 두어 실배포 시 `CloudStack API error 530: Failed to create firewall rule` 발생.
- **확인 방법**: Solid Cloud 실환경 `terraform apply` 로그 및 CloudStack Egress 규칙 상태 diff 확인.
- **조치**: CloudStack Egress `cidr_list`는 목적지가 아니라 **내부 출발지 게스트 대역(`var.network_cidr` = `192.168.10.0/24`)**이어야 하며 VR 구현 후 생성되도록 `depends_on = [module.edge_app, module.data_core, module.model_ops]`를 추가해 6초 만에 10/10 리소스 생성 완료.


### 사례 #7 — Solid Cloud OpenVPN 게이트웨이 SNAT(`10.0.0.10`) 미고려로 인한 Ingress SSH 타임아웃 (실환경 접속, 2026-12-08)
- **맡긴 일**: `terraform/network.tf`의 `cloudstack_firewall`에 최소 권한 VPN 대역 인바운드 규칙 작성.
- **AI의 오류**: 교안 본문의 클라이언트 IP 표기(`10.8.0.0/24`)만 반영해 `cidr_list = ["10.8.0.0/24"]`로 제한했으나, 실제 DKU OpenVPN 연결(`10.8.0.9`) 후 `10.0.1.95:2201` SSH가 전량 타임아웃됨.
- **확인 방법**: `ping 10.0.0.1`(14ms 응답) vs `tracert 10.0.1.95` 진단, W01 교안 25쪽 실제 방화벽 캡처(`10.0.0.0/24`) 교차 대조 및 접속 성공 후 VM 내 `echo $SSH_CLIENT` 실측(`10.0.0.10` 확인).
- **조치**: DKU OpenVPN 서버(`10.8.0.1`)가 클라이언트 트래픽을 **`10.0.0.10`(`10.0.0.0/24`)**으로 SNAT 전달함을 규명하고, `vpn_nat_cidr = "10.0.0.0/24"`를 추가해 `["10.8.0.0/24", "10.0.0.0/24"]`(여전히 `0.0.0.0/0` 미개방, OPA `R1` 통과)로 수정해 4-VM 전체 Ed25519 무비밀번호 SSH 접속 확보.

### 사례 #8 — CloudStack Egress `cloud-init` 경합 · 템플릿 공백 제거(`~}`) 버그 · Docker 29.1.3 병렬 빌드 충돌 (실배포·재현 테스트, 2026-12-08)
- **맡긴 일**: `cloud-init.tftpl` 패키지 자동 설치, `deploy_to_vms.sh`의 `model-ops-1` 배포 및 `destroy → apply` 완전 재현 테스트.
- **AI의 오류**: ① `cloud-init`의 `packages:`가 Terraform `cloudstack_egress_firewall` 적용 5초 전에 실행되어 `model-ops-1`에서 `apt-get` 실패, ② 수정 중 넣은 `%{ endfor ~}`가 다음 줄 개행을 제거해 `usermod -aG`가 `apt-get install` 인자로 붙는 버그 발생, ③ `docker-compose.ops.yml`의 `mock-frontier`·`mock-sllm`이 동일 이미지 태그(`modelport/mock-llm:1.0.0`)를 병렬 빌드하면서 Docker 29.1.3 containerd 스토어에서 `ERROR: image already exists` 충돌 발생.
- **확인 방법**: `model-ops-1`/`edge-app-1` `/var/log/cloud-init-output.log` 및 `run_solidcloud_all.sh`·`destroy → apply` 실측 로그 분석.
- **조치**: ① `cloud-init.tftpl`에 Egress 개방 대기 루프(`curl -sfI https://archive.ubuntu.com`) + `${join(" ", extra_packages)}` 적용, ② `deploy_to_vms.sh`에서 공유 이미지 1회 선빌드(`build mock-frontier && up -d --no-build`)로 교정해 **4/4 VM `cloud-init status: done` + `destroy → apply → /readyz 200` Cold RTO `506초(8분 26초)`** 100% 재현 성공.

### 사례 #9 — Stitch MCP 2단계 대시보드 리디자인 시 외부 CDN·라이트모드 대비 보정 (UI/보안, 2026-12-09)
- **맡긴 일**: Google Stitch MCP(`projects/5501225918268660253`)에 `DESIGN.md` 디자인 시스템을 업로드해 1차→2차 반복 디벨롭으로 `app/gateway/static/console.html` AX 운영 콘솔 고도화.
- **AI의 오류**: ① Stitch 생성 원시 HTML이 `cdn.tailwindcss.com` 및 외부 웹폰트 CDN 링크를 포함해 ModelPort Lite의 엄격한 해시 기반 CSP(`default-src 'none'`, 외부 CDN 0건)와 충돌함, ② 2차 시안의 `Paper 보고서용` 라이트 모드에서 `hr` 초과 경고 행과 시나리오 타일이 어두운 회색 배경으로 겹쳐 대비가 저하됨.
- **확인 방법**: Chrome Playwright 실렌더링으로 Dark/Paper 2종 전체 화면 육안 검수 + DOM 내 `[style]` 속성 전수 검사(`0건`) + `pytest` CSP 테스트(`52/52`) 실행.
- **조치**: 외부 CDN·Tailwind 의존성을 100% 제거한 단일 파일 순수 CSS/JS로 이식하고, Paper 모드의 경고 행·시나리오 타일 표면 토큰(`--mp-crimson-row`, `--mp-surface-2`)을 재보정해 **인라인 `style` 0건 · CSP 위반 0건 · 5단계 동적 연결선 · 로그 필터링 · 4대 아키텍처 불변식 카드**까지 실동작 검증 완료.


### 사례 #10 — 3개 독립 AI 레드팀 감사(SRE/DevSecOps · 빅테크 면접관 Claude · 시니어 UX/QA) 및 전방위 하드닝
- **상황**: 1차 완성본을 채점 루브릭·빅테크 채용 기술 면접·프로덕트 UX 관점에서 **3개 독립 AI(Gemini Pro 채점위원/SRE, Anthropic Claude CLI 빅테크 면접관, Antigravity 시니어 UX/QA)**로 교차 레드팀 공격을 수행한 결과, 겉으로는 동작하지만 실무·면접·엄격 채점에서 감점될 구조적 약점이 다수 발견됨.
- **포착한 주요 오류/누락**:
  1. **백엔드·동시성 (Claude 면접관 지적)**: `departments.budget_month`가 선언만 되고 월 자동 롤오버 미구현, 프로세스 강제종료(`kill -9`) 시 `reserved_usd` 영구 누수(TTL 추적 테이블 부재), SQLite 전용 동시성 테스트(실 PostgreSQL `FOR UPDATE` CI 부재), `actual_usd > reserve_usd` 초과분 침묵, OpenAI `messages[]`·`Idempotency-Key`·무중단 키 교체(`grace_seconds`)·출력 PII 마스킹 부재.
  2. **보안·DevSecOps·인프라 (SRE/채점위원 지적)**: S4 `card 140건`이 `s4_attack.js` `Math.random()` 16자리 소수점 오탐이었음, Trivy `exit-code: "0"` 비차단 게이트, OPA 블랙리스트 우회 가능성, UFW `22/3000 Anywhere` vs 보고서 불일치, Keepalived 로컬 `:8000` 미점검, `deploy_to_vms.sh` 백업 크론 미설치, Grafana burn rate 분모 0 `No data`, `package_submission.ps1` 시크릿 정규식 누락.
  3. **UX·사용성 (시니어 UX/QA 지적)**: 첫 화면 상단을 750px 차트가 점유해 핵심 체험 영역이 하단으로 밀림, 시나리오 `04`가 `#dept`를 `hr`로 영구 납치, 관리자 키 입력 시 매 글자마다 API 호출(Nginx 429 유발), 키 없는 방문자에게 5·6번이 막다른 길(Dry-Run 부재).
- **조치 및 검증**:
  - **Wave 1 (Backend)**: `pii.py`(Luhn 15/16자리+소수점 배제+유니코드 하이픈+혼합구분자+`+82`+출력 마스킹 `X-ModelPort-Output-Redacted`), `store.py`/`sql/init.sql`(UTC 월 롤오버+`budget_reservations` TTL 회수 `DELETE ... RETURNING` 이중차감 방지+원자적 `Idempotency-Key` `409`/`422`+`grace_seconds`), `02-app-role.sh`(2차 레드팀에서 포착된 신규 테이블/컬럼 최소권한 누락 보강 + **실 PostgreSQL 16 `modelport_app` CI에서 `DELETE audit_logs` 거부까지 자동 실증**) → `pytest` **65 passed + 실 PG16 2 passed**.
  - **Wave 2 (DevSecOps/Infra)**: Trivy `exit-code: "1"` 차단 전환, TFLint `v0.54.0` 핀, CI `promtool` 추가, OPA 화이트리스트 강화, UFW CIDR 제한, Keepalived 이중 헬스체크, `/etc/cron.d/modelport-backup` 자동 설치, Grafana/Prometheus `or vector(0)` 보강.
  - **Wave 3 (Signature v5 Console)**: Action-First 상단 파이프라인 + 클릭 기술 스펙 드로어 + `/readyz` 3분할 헬스 스트립 + 실시간 보안 X-Ray + Before/After 비교 렌즈 + 30셀 실시간 동시성 매트릭스 + 1×/10만/100만 콜 ROI 스케일러 + 15초 자동 투어 + Dry-Run(05/06) → Chrome Playwright 전 항목 PASS (`INLINE_STYLE_ATTRS=0`, `CSP_ERRORS=0`).
  - **Wave 4 (Portfolio Storytelling)**: `docs/ADR.md`, `docs/INTERVIEW_FAQ.md` 신설 및 `README.md`/`REPORT.md`/포스트모템 정직성·일관성 100% 동기화.

### 사례 #11 — 3벤더 AI(Gemini Pro · Claude · OpenAI `gpt-6.2-sol`) W01~W14 수업 정합성 감사 및 GPT-6 추론 모델 파라미터 교정 (2026-12-09)
- **상황**: 전체 W01~W14 수업 교안·영상 복습노트·종합기획안 대비 누락 항목을 점검하고 실 LLM 기본 모델을 OpenAI GPT-6 계열(`gpt-6.2-sol`)로 전환하는 과정에서 3개 독립 벤더 AI로 교차 감사를 수행함.
- **포착한 주요 오류/누락**:
  1. **OpenSSH First-Match-Wins 오판 (GPT-6.2-sol 지적)**: `cloud-init.tftpl`이 `99-modelport-hardening.conf`로 `50-cloud-init.conf`를 덮어쓴다고 가정했으나, OpenSSH는 먼저 매칭된 설정이 우선하므로 `99-`는 `50-`을 덮어쓸 수 없음.
  2. **`gpt-6.2-sol` 추론 토큰 전량 소진 & Chat Completions 툴콜 거부 버그 (실 API/에이전트 검증 포착)**: OpenAI GPT-6 추론 모델에 `max_completion_tokens`만 전달하면 내부 `reasoning_tokens`가 예산 전량을 소비해 빈 응답(`len=0`)을 반환하고, PydanticAI `OpenAIChatModel`로 툴을 호출하면 OpenAI가 `ModelRequestRejectedError`로 거부해 `FunctionModel`로 조용히 폴백하던 문제를 실호출에서 포착.
  3. **W01~W14 수업 핵심 누락 & 과장 표현 (Gemini Pro · Claude · GPT-6.2-sol 공통 지적)**: ① 4개 Compose 파일에 컨테이너 자원 상한(`deploy.resources.limits`) 부재, ② 단일 스테이지 Dockerfile & `trivy image` 미연동, ③ W13 Slow Burn(`6×`, `ticket`) 부재, ④ W07 전송 암호화 경계(내부 평문 구간)·W06 Alertmanager 미배치·W12 K8s `Secret` base64 비암호화 주의 누락, ⑤ FinOps 민감도 SVG 차트 누락, ⑥ S1("외부 프로브"·"무중단") 및 S4(예약 로테이션 vs 경보 대응) 표현 범위 과장, ⑦ 문서 간 테스트 건수(`61`/`65`/`70`/`72`) 불일치.
- **조치 및 검증**:
  - `cloud-init.tftpl`을 **`00-modelport-hardening.conf`**(사전순 최우선)로 교정하고 `.claude/settings.json`에 `tf.plan`/`tfplan.json` 읽기 거부 추가.
  - `app/gateway/upstream.py`에서 GPT-5/6 계열에 `max_completion_tokens >= 1024` + **`reasoning_effort="low"`** + 빈 응답 검증을 적용하고, Anthropic 경량 백업 `claude-haiku-5-5`에도 기본 adaptive thinking으로 인한 빈 텍스트 `502`를 실측 포착해 **`thinking: {"type": "disabled"}`** 적용(지연 `1,479ms → 884ms` 단축). `app/gateway/agent.py`에서 GPT-5/6 계열에 **`OpenAIResponsesModel`**(`openai_reasoning_effort="low"`) 자동 선택, `app/gateway/main.py`에 보안 우선 **OpenAI SSE 스트리밍(`stream=true`)** 추가 및 전용 회귀 테스트 3종 추가.
  - 두 `Dockerfile`을 `builder→runtime` 멀티스테이지 + `apt-get upgrade` + OCI `GIT_SHA` 라벨로 개편하고 CI 5번째 잡(`container-supply-chain`: 빌드·SHA 검증·컨테이너 런타임 스모크·Blocking `trivy image --ignore-unfixed`)을 가동한 직후, 실제 베이스 이미지 `setuptools 70.3.0`에서 **`CVE-2025-47273` (HIGH, Path Traversal, Fixed `78.1.1`)**가 CI `#48252534092`에서 실차단됨 → 멀티스테이지 런타임에서 불필요한 빌드 도구(`pip`/`setuptools`/`wheel`/`ensurepip`) 완전 제거(공격 표면 축소) + `scanners: vuln`(시크릿은 전용 Gitleaks 잡 분리, `anthropic` SDK docstring 오탐 제거) 후 **5/5 잡 전량 GREEN** 검증 완료. Grafana W02 RAM·Disk I/O 2패널 추가(총 29지표·34블록), k6 `MODE=open`(Open-Model), `verify_terraform_idempotence.sh`, 전 Compose 자원 상한·Slow Burn `6×`·`finops-sensitivity.svg`·W07 경계 도식·v6 실AI 콘솔 캡처·전 문서 테스트 건수(`73 + 2 = 75건`) 100% 동기화 완료.
