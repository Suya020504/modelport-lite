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
2. **자동 테스트 & 정적 분석**: `python -m pytest -v` (**75/75** 단위·하드닝·콘솔 422 분리·PydanticAI HITL·GPT-6 Responses·OpenAI SSE PASS + GitHub Actions 실 PostgreSQL 16 `modelport_app` 최소권한 **2/2** PASS = **총 77건**), Blocking `trivy config` (`terraform`·`app`·`docker-compose.yml` 0 CRITICAL/HIGH) + **Docker 멀티스테이지 빌드·OCI 커밋 SHA 추적·Blocking `trivy image --ignore-unfixed`**, `gitleaks` (no leaks found), `promtool check/test rules` (**21 rules, 5 unit cases PASS**), `nginx -t` (syntax OK), `pglast` (SQL 파싱 OK), `terraform fmt/validate` + `conftest`(OPA 화이트리스트 5-VM 정상 6/6 통과 + 5/5 위반 차단).
3. **실제 운영 실측 (Solid Cloud 5-VM HA 배포 단계 + v1 4-VM 기준선 보존)**: v2 5-VM HA(`8 vCPU / 16 GiB`, `NAT 10.0.1.105`) 실배포·`plan -detailed-exitcode 0`·W01/W02/W05/W10/W12/W13(`2×2` 통제 요인 실험·Open-Model·cgroup v2 CPU 스로틀링)·S1 Before/After 동시 복합 장애·S4 클린 재실측(`pending→firing`)·W14 백업/복원 및 PG16 Primary→Standby 무재기동 자동 쓰기 복구(`12s`) 전 항목 실측 및 `terraform destroy` 정리 완료(`REMAINING_STATE=0`). (직전 v1 4-VM `506s` Cold RTO 등 원본은 `evidence/4vm_baseline_archive/`에 보존.)

---

## 3. AI가 틀렸던 사례 분석 (총 12건 포착·교정)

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
  - 두 `Dockerfile`을 `builder→runtime` 멀티스테이지 + `apt-get upgrade` + OCI `GIT_SHA` 라벨로 개편하고 CI 5번째 잡(`container-supply-chain`: 빌드·SHA 검증·컨테이너 런타임 스모크·Blocking `trivy image --ignore-unfixed`)을 가동한 직후, 실제 베이스 이미지 `setuptools 70.3.0`에서 **`CVE-2025-47273` (HIGH, Path Traversal, Fixed `78.1.1`)**가 CI `#48252534092`에서 실차단됨 → 멀티스테이지 런타임에서 불필요한 빌드 도구(`pip`/`setuptools`/`wheel`/`ensurepip`) 완전 제거(공격 표면 축소) + `scanners: vuln`(시크릿은 전용 Gitleaks 잡 분리, `anthropic` SDK docstring 오탐 제거) 후 **5/5 잡 전량 GREEN** 검증 완료. Grafana W02 RAM·Disk I/O 2패널 추가(총 29지표·34블록), k6 `MODE=open`(Open-Model), `verify_terraform_idempotence.sh`, 전 Compose 자원 상한·Slow Burn `6×`·`finops-sensitivity.svg`·W07 경계 도식·v6 실AI 콘솔 캡처·전 문서 테스트 건수 동기화 완료.

### 사례 #12 — 5-VM HA 업그레이드 3벤더 리뷰 · 동료 Codex 평가 4건 지적 · PG16 WAL 컬럼 및 콘솔 HTTP 422 오표시 교정 (2026-12-09)
- **상황**: 4-VM에서 5-VM HA(PostgreSQL 16 Streaming Replication Primary-Standby)로 확장하며 3벤더 AI(Gemini Pro · Anthropic `claude-haiku-5-5` · OpenAI `gpt-6.2-sol`) 사전 설계 레드팀과 별도 Codex 평가 세션의 수업 원자료·루브릭 기반 4건 지적을 교차 반영함.
- **포착한 주요 오류/함정**:
  1. **콘솔 HTTP 422 오류 유형 미분리 & 백엔드 명칭 고정 표시 (Codex 실브라우저 재현 포착)**: `app/gateway/static/console.html`이 서버의 `HTTP 422`를 `error.type` 구분 없이 모두 "개인정보 차단"으로 표시·집계해, 동일 `Idempotency-Key`에 다른 본문을 보낸 `422 idempotency_payload_mismatch`까지 PII 카운터를 올리고 "원문 0건 저장 증명"을 출력하는 버그가 존재함. 또한 로컬 SQLite/로컬캐시 실행 시에도 상단 배지 및 SRE 에이전트 요약이 `PG 정상 / Redis 정상`으로 고정 표기됨.
  2. **110초 부하 시험 `0/N` 오류와 30일 가용성 SLO `99.5%` 혼동 및 2요인 동시 변경 (Codex 지적)**: 110초 k6 무오류를 30일 SLO `PASS`로 표기한 과잉 판정과, 앱 대수(1→2대)·캐시(OFF→ON)를 동시에 변경해 개별 기여도를 분리하지 못한 실험 설계 한계를 지적받음.
  3. **5-VM PG16 복제 설계 함정 & 실측 SQL 오기 (Claude·GPT-6.2-sol 사전 리뷰 & 실환경 포착)**: ① `REDIS_HOST`를 멀티호스트 `PG_HOST`와 공유하면 Redis가 Standby로 붙어 깨짐(독립 유지 필요), ② `postgres-exporter`가 `pg_stat_statements` 미설치 시 오류를 유발하므로 `--no-collector.stat_statements` 필수, ③ 실배포 직후 `run_solidcloud_all.sh`에서 AI가 `pg_stat_wal_receiver`에 존재하지 않는 `received_lsn` 컬럼을 작성해 SQL 오류가 발생함(PG16 정식 컬럼은 `flushed_lsn` + `pg_last_wal_replay_lsn()`), ④ `package_submission.ps1`에 신규 `docker-compose.data-standby.yml` 누락 포착.
- **조치 및 검증**:
  - `main.py`(`/readyz` `backends` 필드 추가)·`agent.py`(실제 `backends` 반영)·`console.html`(HTTP 422 `pii_detected` vs `idempotency_payload_mismatch` vs unknown 완전 분리 + 실제 백엔드 배지 + `s4_db_zero_raw_prompt.log` 연결) 수정 후 `pytest` 회귀 테스트 2건 추가(**75 passed + CI PG16 2 = 77건**) 및 Chrome Playwright E2E(`pii_seq=[1건,1건,1건]`, `st3='422 요청 키 충돌 ↩'`, `csp_err=0`)로 실브라우저 검증 완료.
  - Solid Cloud 5-VM HA(`8 vCPU / 16 GiB`, `NAT 10.0.1.105`) 실환경에서 **통제 `2×2` 요인 실험(`w13_factorial_2x2.log`)**, **Open-Model(`0 dropped`)**, **cgroup v2 CPU 스로틀링(`0.25 vs 1.00 CPU`, `4.83× RPS`)**, **S1 Before(`20s` 중단) vs After 동시 복합 장애(`55/55 healthz`, `881/905 chat`, `0 5xx`, `396` 폴백)**, **S4 클린 재실측(`1,821/1,821` 체크, 카드 오탐 `0건`, `inactive→pending→firing` 실측)**, **PG16 Primary 중단→`pg_promote()`(`4s`)→무재기동 양 Edge 자동 쓰기 복구(`12s`, `5/5` 카나리 무손실)** 전 항목을 실측 완료하고 `terraform destroy`(`11 destroyed`, `REMAINING_STATE=0`)로 깔끔히 정리함. 4-VM 원본은 `evidence/4vm_baseline_archive/`에 버전 구분 보존하고 전 문서·PDF·ZIP을 5-VM 기준으로 100% 통일 완료.

### 사례 #13 — 당근 SEED v3 시맨틱 토큰 기반 AI 디자인 슬롭 제거(`26→12`색 · `12→7`타이포) 및 운영 인사이트 3축 GPT-6.2-sol 단독 레드팀 심사·교정 (2026-12-11)
- **상황**: 메이커 에반의 오픈소스 디자인 시스템(당근 SEED v3) 기반 AI 디자인 슬롭 제거 방법론과 운영 자동화 3대장(운영 브리핑 · 세컨드 브레인 · 데이터 기반 워크플로우 추천)을 ModelPort Lite v7 콘솔·백엔드에 내재화하며, 직접 구현 후 OpenAI `gpt-6.2-sol` 단독 레드팀 심사와 실브라우저 Playwright DOM 계측을 수행함.
- **포착한 주요 오류/약점**:
  1. **기존 v6 콘솔의 전형적인 AI 생성 디자인 분포 수렴 (실브라우저 DOM 계산 스타일 실측 포착)**: Playwright `getComputedStyle()` 전수 조사 결과 라이트 **`26색`**(따뜻한 크림색 `#f6f6f4`·`#fafaf8` 배경 및 상태별 파스텔 배경·테두리 남발), 다크 **`27색`**, 글자 크기 **`12종`**(`10.5/11.5/12.5/13.5/15.5px` 반픽셀 5종), 모서리 반경 **`6종`**(`4/5/8/9/12/999px`), 브라우저 기본 `<input type="checkbox">`의 `rgb(0,0,0)`/`rgb(128,128,128)` 색상 누수가 확인됨.
  2. **운영 인사이트 3축 설계 시 보안·테넌트·가드레일 침해 위험 (`gpt-6.2-sol` 사전 레드팀 5대 차단 지적)**: ① 외부 `@seed-design/css` CDN 로드 시 `default-src 'none'` Strict Hash CSP 파괴, ② PG 스키마 변경 시 `s1_backup_restore.log` 5테이블 증빙 및 `modelport_app` 최소권한 불일치, ③ 세컨드 브레인 메모에 PII 입력 또는 타 부서 워크플로우 조회 시 데이터 유출 위험, ④ 추천 템플릿 클릭이 5단계 검문소를 우회하거나 표본 0건에서 가짜 절감률을 표시할 위험, ⑤ 핫패스 텔레메트리 오류가 `/v1/chat/completions` 응답을 실패시킬 위험.
  3. **구현 검증 및 `gpt-6.2-sol` 사후 최종 심사에서 포착한 결함 4건**: ① `upstream.py` `set_fault()`가 `mock` 모드에서 `fault_status()`를 갱신하지 않아 운영 브리핑이 503 장애를 놓치던 버그, ② 라이트 모드 경고 텍스트 `--seed-warning: #9b7821`이 `#f7f8f9` 위에서 대비 `3.9:1`(WCAG AA `4.5:1` 미달)이었던 점 → **`#785806`(`6.2:1`)**으로 보정 및 전 토큰 대비 자동 검증 추가, ③ 세컨드 브레인 `search_brain()`의 기본 스코프(`fleet`) 및 미인식 HITL 타깃의 전 부서 노출 가능성·임의 `X-Workflow-ID` 헤더 스팸에 의한 메모리 무한 증가 위험(`gpt-6.2-sol` 지적) → `allowed_scope` 필수화 + `admin_only`/`public`/부서 격리 분리 + 락 내부 단조 증가 HITL 시퀀스 + 등록 `(dept_id, workflow_id)` 화이트리스트 상한 + `node_local_in_memory` 휘발성 뷰 명시로 봉쇄, ④ `ops_hub.py` 마크다운 정제 시 `monthly_budget_usd` 밑줄 삭제 및 `[검색]` 버튼 줄바꿈 깨짐 교정.
- **조치 및 검증**:
  - `docs/DESIGN_SYSTEM.md`, `AGENTS.md`, `CLAUDE.md`, `THIRD_PARTY.md`(SEED v3 `Apache-2.0` 출처 및 변경 고지)를 수립하고 `console.html`을 **테마당 정확히 12개 `--seed-*` 시맨틱 색상 토큰(쿨 뉴트럴 `#f3f4f5`/`#0e1014` + 코발트 브랜드 오버라이드), 7개 정적 글자 크기(`11/12/13/14/16/20/24px`), 4개 반경(`4/8/12/9999px`), 커스텀 체크박스/SVG 프로그레스 바**로 재구축.
  - `app/gateway/ops_hub.py`, `main.py`, `agent.py`(4번째 읽기 전용 도구 `search_ops_second_brain` + HITL 승인 결과 세컨드 브레인 자동 기록), `upstream.py`(`mock` 모드 `fault_status()` 동기화)를 구현하고 정적 SEED Doctor + 거버넌스 루프 단위 테스트 5건 추가(**단위 `80/80 PASS` + 실 PG16 CI `2/2` = 총 `82건`**).
  - 재현 스크립트 `scripts/audit_seed_design.py`로 동일 뷰포트(`1440×960`) 라이트·다크·양쪽 탭 전수 검증 결과 **고유 색상 `26/27 → 12색`, 글자 크기 `12 → 7종`, 반경 `6 → 4종`, 인라인 `style` `0건`, CSP/런타임 오류 `0건`, 외부 요청 `0건`** 달성(`evidence/seed_design_dom_audit.json`, `evidence/console_ops_insights.png`).

### 사례 #14 — 도식·문서 구 수치 불일치 전수 감사, 세컨드 브레인 마크다운 파서·백틱 누수 버그 수정 및 정량 예측↔LLM 2계층 거버넌스(`ADR-007`) 확장 (2026-12-11)
- **상황**: 최종 제출 전 전체 SVG 도식·문서·콘솔 DOM·원시 실측 로그(`evidence/*`) 간 수치 정합성을 전수 대조하고, 제조·유통(CPG) 도메인의 MLOps 정량 예측↔생성형 LLM 리포팅 분리 아키텍처를 W01~W14 수업 원리에 맞춰 레퍼런스 확장(`ADR-007`)함.
- **포착한 주요 오류/불일치**:
  1. **SVG 도식 및 `PRD.md`의 구 버전 수치 잔존**: `architecture-5vm.svg`(`12타깃` vs 실측 `13타깃`), `devsecops-cicd.svg`(`4개 차단 게이트/18 rules/70건/4-VM` vs 실제 `5개 잡/21규칙/80+건/5-VM`), `pipeline-5step.svg`(`75건`), `PRD.md`(`27패널` 및 하단 `4-VM` 행), 미사용 `docs/prototypes/`(`$128`/`4-VM`)의 잔존 불일치를 정적 감사 스크립트로 포착.
  2. **콘솔 HTML 백틱(`` ` ``) 원문 노출 및 `ops_hub.py` 불릿 파서 중복 접두사 버그**: `console.html` 설명문 6곳에서 마크다운 백틱이 HTML에 그대로 노출되었고, `ops_hub.py` `reindex_documents()`가 `ADR.md` 제목의 백틱을 제거하지 않으며 `_extract_bullet_section()`이 하위 번호 목록을 놓쳐 `"한계 · 되돌림 기준: 기각한 대안: 되돌림 기준:"`처럼 빈 라벨이 중첩되던 버그를 실브라우저 캡처 검수로 발견.
  3. **Grafana `0 No data` 문구와 실제 보안 캡처 간 불일치**: `evidence/grafana_ax_portal_security.png`의 `예산 차단 429 (부서별)` 패널은 해당 구간 `429` 발생이 `0`건이어서 Prometheus 카운터 라벨 시계열 미방출로 `No data`가 표시되는 정상 동작인데, 보고서 본문 두 곳에 `"0 No data"`로 일괄 표기되어 있던 점을 교정.
- **조치 및 검증**:
  - 미사용 `docs/prototypes/` 삭제, 4개 기존 SVG 수치·레이아웃 교정(화이트 `#FFFFFF` 캔버스, 교차 화살표 제거, 동사 라벨 추가) 및 신규 2계층 거버넌스 도식 `docs/diagrams/cpg-mlops-llm-governance.svg` 제작 후 헤드리스 Chrome 렌더링 시각 검수(텍스트 겹침·잘림 0건 확인).
  - `console.html`의 백틱 6곳을 `<code class="code-chip mono">`로 치환하고 좌측 컬러 보더(`border-left: 3px`)를 제거, 오픈소스 **Lucide Icons (`v0.469.0`, `ISC`)** 인라인 스트로크 아이콘으로 통일. `ops_hub.py`에 `_strip_md_inline()`과 계층형 `_extract_bullet_section()` 교정 및 합성 `SELECT` 전용 CPG 정량 스냅샷 워크플로우 2종 추가, `S1`/`S4` 포스트모템에 W14 `5 Whys` 및 `Terraform HCL diff` 보강 후 `pytest 80/80 PASS` 및 `audit_seed_design.py` 통과 확인.


### 사례 #15 — 화면의 오류 판정과 실험 수치 대조 (2026-12-13)

- **문제** · 기존 화면은 동시 요청에서 성공 이외의 응답을 모두 예산 초과로 집계했다. 캐시 비교는 같은 요청에서 측정하지 않은 응답 시간을 사용할 수 있었다. 보고서는 교체 뒤 3초를 제외하고 집계한 구 키 거부 건수로 1초 안에 폐기했다고 판단했다.
- **확인** · Codex에서 응답 유형별 분기, `tests/load/s4_attack.js`의 집계 시점과 원본 k6 JSON을 대조했다. 110초 실험의 평균 모의 단가 감소율은 반올림 전 값을 사용하면 31.0%였다.
- **수정** · 예산 초과는 `429`와 `budget_exceeded`가 함께 확인된 경우만 센다. 캐시 비교는 같은 질문의 연속 응답을 사용한다. 키 교체 뒤 집계한 990건의 인증 거부와 최초 차단 시간 미측정을 구분했다. 콘솔과 제출 문서를 같은 기준으로 수정했다.
- **추가 확인** · 첫 화면을 직원용 요청과 운영 분석으로 나눴다. 처리 과정 설명 버튼에 시연 이벤트가 함께 실행되던 문제는 브라우저 회귀 검사에 포함했다. 짧은 요청 30건이 모두 예산 안에 드는 경우를 발견해 교육 일정 요약을 시험 입력으로 사용했다. 승인과 차단 건수는 원장에서 확인할 수 있다. 시연 영상은 모의 모델로 로컬에서 녹화했고 5대 환경을 다시 배포하지 않았다.
- **응답 경로 재현** · 첫 요청이 끝나자마자 개인정보 검사용 질문을 보냈다. 두 번째 단계에서 차단됐는데 이전 요청의 지연된 화면 갱신 때문에 예산 정산과 응답 완료도 표시됐다. 서버 응답으로 상태를 먼저 확정하고 강조 효과만 재생하도록 수정했다. `scripts/audit_seed_design.py`에서 같은 순서로 실행해 차단 뒤 세 단계가 생략되는지, 다시 보기의 추가 전송이 0건인지, 동작 줄이기가 즉시 적용되는지 확인했다.
