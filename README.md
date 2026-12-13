# Suya AI Desk

**같은 질문을 두 번 하면 왜 한 번만 비용이 들까요?**

마케팅팀이 방금 받은 답변은 그 팀 안에서 다시 쓸 수 있습니다. 개발팀이 같은 질문을 하면 두 팀의 자료를 섞지 않도록 새 답변을 받습니다. 개인정보가 들어 있거나 예산이 부족하면 AI에 보내기 전에 멈춥니다. 이 과정을 기록해 관리자가 질문 원문 없이도 부서별 비용과 차단 사유를 확인할 수 있게 했습니다.

### 압축을 푼 뒤 가장 먼저 볼 파일

**[00_먼저_열기.html](00_먼저_열기.html)**을 Chrome이나 Edge에서 열면 됩니다. ZIP 전체를 풀고 열어야 문서와 영상까지 연결됩니다. 서버 설치와 개인 계정이 필요 없습니다. GitHub에서 보신다면 [시연 영상](docs/demo.mp4)이나 [보고서 PDF](docs/REPORT.pdf)를 먼저 열어 보세요.

| 궁금한 점 | 확인할 곳 | 관찰한 결과 |
|---|---|---|
| 직원이 질문하면 어디에서 비용이 생길까? | 첫 화면의 **질문과 비용** · 보고서 18쪽 | 5건 중 새 답변은 2건, 재사용은 1건, 전송 전 차단은 2건입니다. |
| 예산이 남았는데 왜 멈췄을까? | **부서별 사용액 비교 → 인사팀** | 한도 14원 중 1.90원이 남아도 다음 답변의 비용을 미리 확보할 수 없었습니다. |
| 장애가 발생해도 질문할 수 있을까? | **장애와 복구** · 보고서 11~12쪽 | 모의 AI 한 대가 멈추면 다른 모델을 호출합니다. 예산 장부가 멈추면 추가 지출을 막습니다. |
| 왜 서버가 5대일까? | [구성도](docs/diagrams/architecture-5vm.svg) · [실측](docs/REBUILD.md) · 보고서 30쪽 | 첫 주소와 중앙 모델이 멈추자 한 주소만 쓸 때는 0/20건, 대체 주소와 예비 모델을 쓰면 20/20건 성공했습니다. 응답 시간은 목표를 넘겼습니다. |

첫 화면의 **18개 사례**는 저장한 모의 시험 결과입니다. 부서별 비교는 별도 실습 161건을 보여줍니다. 직접 요청을 보내거나 다른 컴퓨터에서 재측정하려면 아래 실행 방법을 사용하세요.

[보고서 원고](docs/REPORT.md) · [시연 영상 1분 6초](docs/demo.mp4) · [29개 평가 근거](docs/ASSESSMENT.md) · [실험 조건과 재현 방법](docs/VERIFICATION.md) · [AI 활용과 오류 수정](ai-log.md) · [자동 검사](https://github.com/Suya020504/modelport-lite/actions)

**공개 저장소** [github.com/Suya020504/modelport-lite](https://github.com/Suya020504/modelport-lite)

![부서별 AI 사용액과 처리 결과를 보여 주는 대시보드](evidence/console_start.png)

> 모의 AI와 합성 자료를 썼습니다. 12월 9일 실험과 14일 보완 시험은 학교 클라우드에서 진행했습니다. 14일에는 [서버 5대를 삭제 후 재생성](docs/REBUILD.md)했고 [마지막 반납까지 확인](evidence/solid_ha/lifecycle.jsonl)했습니다. 첫 화면과 영상은 로컬에서 촬영했습니다.

## 바로 실행하기

기록을 다시 만들려면 서버를 따로 켜지 않고 의존성 설치 후 `python scripts/verify_casebook.py`를 실행합니다. 부서별 권한과 HTTP 응답, 두 모델의 호출 횟수와 추가 지출액을 검증하고, 같은 질문으로 30쌍을 비교합니다.

### 대시보드에 직접 요청 보내기

Python 3.12 또는 3.13 환경에서 압축을 푼 학번 폴더나 저장소 루트로 이동합니다. 의존성 설치에는 인터넷이 필요합니다. 설치한 뒤에는 아래 명령으로 네트워크 연결 없이 로컬 모의 AI 두 대를 실행합니다. OpenVPN, Docker, 데이터베이스 서버, 유료 API 키, 별도 환경변수는 필요하지 않습니다.

```bash
python -m pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python scripts/run_live_local.py --demo
```

1. [대시보드](http://127.0.0.1:8000/)에서 **사용액**, **토큰**, **답변 수**를 바꿔 부서별로 비교합니다. **요금 내역**을 열면 입력과 출력 토큰, 환율과 기준일이 보입니다. 실습 예시 161건은 미리 측정한 결과입니다.
2. **이번 달**은 접속한 부서의 기록입니다. 실습용 관리자 키를 설정에 입력하면 네 부서를 봅니다. 오프라인에서는 1달러당 1,400원으로 환산합니다. 영상처럼 공개 환율을 쓰려면 실행 명령 끝에 `--live-fx`를 붙이세요. 조회 실패 시 환율을 지어내지 않고 달러로 표시합니다.
3. **비용 비교**에서 **월 1만 건과 비교**를 누릅니다. 사용량이 적으면 아낀 금액보다 별도 서버 운영비가 더 커집니다. 시뮬레이션은 실제 사용 기록을 바꾸지 않습니다.
4. **기능 시연**에서 같은 질문 두 번 보내기, 개인정보 차단 확인, 인사팀 예산 한도 확인을 실행합니다. **대시보드 → 이번 시연**에는 이 페이지에서 보낸 요청만 모입니다. **경로 다시 보기**는 추가 요청을 보내지 않습니다.

포트가 사용 중이면 `python scripts/run_live_local.py --demo --demo-port 8010`으로 시작하고 [8010번 주소](http://127.0.0.1:8010/)를 엽니다. Ctrl+C로 종료하면 임시 데이터베이스가 정리됩니다.

로컬 시연은 SQLite와 메모리 캐시를 사용합니다. 부하와 장애 실험은 Solid Cloud의 PostgreSQL 16과 Redis 환경에서 진행했습니다. 시연용 모의 모델은 실제 업무 문서를 요약하지 않습니다. 화면에는 처리 결과, 모의 비용과 응답 시간이 표시됩니다.

[실습 예시](evidence/console_dashboard.png) · [이번 달](evidence/console_ops_insights.png) · [인사팀 상세](evidence/console_team_detail.png) · [반복 질문](evidence/console_repeat_result.png) · [예산 한도](evidence/console_graphite_live.png) · [3분 시연 순서](docs/INTERVIEW_FAQ.md) · [공개 환율을 적용한 화면](evidence/meter_overview_live.png)

[실습 예시 재현](scripts/record_dashboard_example.py)은 모의 서버에 161건을 보내 새 답변 104건, 이전 답변 재사용 45건, 개인정보 차단 7건, 예산 차단 5건을 확인합니다. 1회 실행에서 얻은 교육용 예시입니다. 아래 다섯 요청과 학교 클라우드 실측은 각각 별도 시험입니다.

## 자동 집계는 어떻게 확인하나요?

- **회사 앱의 요청**은 처리 기록을 저장하면 대기 중인 화면에 바로 반영됩니다. 다른 서버에서 처리한 내역도 약 5초마다 확인합니다. 이 창구가 답변을 재사용하거나 전송 전에 차단한 경우에는 새 토큰을 더하지 않습니다.
- **회사 계정의 보고서**는 연결한 OpenAI 프로젝트와 Claude 워크스페이스에서 1분마다 조회합니다. 공급사가 집계하기까지 시차가 있습니다. 문서 전용 프로젝트 금액은 총액의 일부입니다. [회사 계정 연결과 검증 방법](docs/METERING.md)을 참고하세요.
- **개인용 조회**는 별도 프로그램입니다. 본인 PC에서 이미 로그인한 Codex와 Claude Code의 구독 한도를 확인할 수 있습니다. 수업 시연 서버는 개인 계정에 접근하지 않습니다. [개인용 실행 방법](docs/METERING.md#개인용-조회)을 참고하세요.
- **원화**는 활성 화면에서 1분마다 공개 환율 정보를 확인합니다. 환율 제공처의 공시 주기와 조회 주기는 다릅니다. 원래 달러 비용은 유지됩니다.

[자동 집계 시험](scripts/verify_usage_sync.py)은 브라우저를 건드리지 않고 별도 앱에서 질문을 보냅니다. [공개 환율과 47토큰의 계산 결과](evidence/meter_fx_live.json)를 확인할 수 있습니다. 회사 계정과 유료 모델의 실제 내역은 사용하지 않았습니다. [공급사 형식 시험](tests/unit/test_metering.py)은 합성 응답을 사용합니다.

## 회사 앱에서 보낸 질문은 어디까지 갈까?

![서로 다른 부서에서 보낸 다섯 요청과 AI 서버 호출 두 번](docs/diagrams/team-usage.svg)

다음 명령은 별도 프로그램이 HTTP로 질문을 보내고 모의 AI 서버 두 대의 호출 횟수를 읽습니다. 실행 중인 대시보드, 유료 API, 학교 클라우드와 연결하지 않습니다. 별도 시험용 서버를 로컬에 띄워 확인한 뒤 닫습니다.

```bash
python scripts/verify_request_path.py
```

[확인한 결과](evidence/request_path_local.log)는 질문 5건에 AI 호출 2회였습니다. 같은 부서의 반복 질문과 두 종류의 차단은 호출 0회였습니다. 예산 차단을 확인하기 위해 이 시험의 인사팀 한도만 0.000001달러로 낮췄습니다.

## 무엇을 확인했나

| 질문 | 관찰한 결과 | 원본 기록 |
|---|---|---|
| 같은 문장을 다른 부서가 보내면 어떻게 될까? | 개발팀 첫 요청 369.25ms, 같은 팀의 반복 요청 26.88ms, 재무팀의 같은 요청 360.01ms였습니다. 재무팀은 답변을 새로 받았습니다. | [부서별 비교](evidence/w05_cache_miss_vs_hit.log) |
| 캐시와 서버 증설 중 어느 쪽이 효과가 있었나? | 앱 한 대에서 캐시를 켜자 평균이 409.36ms에서 288.30ms로 줄었습니다. p95 감소 폭은 5.11ms였습니다. 네 조합을 75초씩 한 번 측정했습니다. | [네 조건의 실험](evidence/w13_factorial_2x2.log) |
| 두 변경을 함께 적용한 결과는 무엇인가? | 110초 시험에서 초당 처리량 28.05→32.03건, 평균 지연 413.62→270.50ms, 요청당 모의 비용 31.0% 감소를 관찰했습니다. | [개선 전](evidence/k6_baseline.json) · [개선 후](evidence/k6_improved.json) |
| 상태 점검이 성공하면 채팅도 성공했나? | 복합 장애 때 내부 상태 점검은 55회 모두 성공했지만, 채팅은 905건 중 881건만 성공했습니다. 성공률 97.35%로 99% 목표에는 미달했습니다. | [S1 장애 대응](scenarios/S1_failover_postmortem.md) |
| 주 DB가 멈췄을 때 다시 쓸 수 있었나? | 12월 9일에는 내부 주소로 첫 쓰기까지 12초가 걸렸습니다. 14일에는 DB와 Redis를 함께 멈춘 뒤 4.470초에 처음 성공했습니다. 6.903초에 503이 다시 나왔고, 두 외부 포트의 성공을 모두 확인한 때는 8.572초였습니다. | [9일 DB 전환](evidence/pg_replication_failover.log) · [14일 별도 시험](evidence/solid_ha/round2-data_failover.json) |
| 노출된 키를 교체한 뒤에는? | 예약한 교체 시각에서 3초가 지난 뒤부터 이전 키 요청 990건이 모두 거부됐습니다. 최초 차단 시각은 측정하지 않았습니다. | [S4 보안 사고 대응](scenarios/S4_security_postmortem.md) |

**해석할 때 주의할 점**은 세 가지입니다. 첫째, 단기 부하 시험으로 30일 가용성 목표 99.5%를 판정할 수 없습니다. 둘째, 75초 실험의 부서 목록은 기록상 마케팅·개발·재무팀이고 재실행 스크립트는 키 교체 실습이 끝난 뒤에도 요청할 수 있도록 개발·재무팀만 사용합니다. 셋째, 요청당 비용 감소율 31.0%와 월간 예상 절감률 38.3%는 계산 조건이 다릅니다.

## 학교 클라우드에서 구성한 환경

![가상머신 5대의 역할과 접속 경로](docs/diagrams/service-layout.svg)

8 vCPU와 메모리 16 GiB에 요청 서버 2대, DB 2대, 모델·관측 서버 1대를 배치했습니다. 12월 14일에는 [요청 서버별 예비 모델](config/edge-local-model.yml)과 [두 접속 경로를 쓰는 앱](app/dual_entry.py)을 시험했습니다. 443과 8443의 고정 매핑을 유지하고 연결 실패 때만 다른 주소를 선택합니다. 고정 URL을 쓰는 브라우저, 전송 중 요청, 공통망 장애는 별도 과제입니다.

[요청 경로](docs/diagrams/request-path.svg) · [배포 절차](docs/diagrams/deploy-steps.svg) · [장애와 키 유출 대응](docs/diagrams/scenario-response.svg) · [설계 대안](docs/ADR.md)

## 수업 내용과 증빙

| 주차 | 수업에서 배운 내용과 적용한 부분 | 확인 자료 |
|---|---|---|
| 1~2 | VPN 접속, 연결 구간별 소요 시간, 프로세스부터 외부 응답까지 확인 | [시간 기록](evidence/request_timing.csv) · [웹 진단](evidence/w02_4step_diag.log) |
| 3~4 | 단일 장애점과 부하 분산, 서버 전환 | [단일 경로](evidence/s1_before_single_edge.log) · [내부 가상 IP](evidence/s1_curl_probe.log) · [Nginx 설정](config/nginx/nginx.conf) |
| 5 | 부서별 캐시 조회, 장애 시 우회 | [캐시 구현](app/gateway/cache.py) · [테스트](tests/unit/test_cache.py) |
| 6~7 | 모니터링·경보와 최소 권한 | [경보 기록](evidence/s4_alert_transitions.log) · [방화벽 및 SSH 확인](evidence/vm_hardening_ufw_sshd.log) |
| 8 | 설계 선택과 시행착오를 설명하는 방법 | [설계 기록](docs/ADR.md) · [검증 기록](ai-log.md) |
| 9 | Terraform 생성·정리·재구축 | [5대 두 번 생성 및 정리](evidence/solid_ha/lifecycle.jsonl) · [두 번째 배포 검증](evidence/solid_ha/round2-progress.jsonl) · [4대 기준선](evidence/4vm_baseline_archive/terraform_repro_rto.log) |
| 10~12 | 이미지 빌드, 자원 상한, 서버 상태와 준비 상태 구분 | [빌드](evidence/docker_multistage_metrics.log) · [CPU 제한 실험](evidence/w13_cpu_throttling.log) |
| 13~14 | 부하 시험, 서비스 수준 목표, 백업 복원과 장애 기록 | [도착률 시험](evidence/k6_open_model.json) · [백업 복원](evidence/s1_backup_restore.log) |

12월 14일 학교 클라우드에서 **VM 5대와 네트워크 관련 자원 6개**를 두 번 만들고 두 번 반납했습니다. [삭제 시작](evidence/solid_ha/lifecycle.jsonl)부터 [양쪽 HTTPS 준비 확인](evidence/solid_ha/round2-progress.jsonl)까지 약 **358초**가 걸렸습니다. 삭제가 끝난 시점부터는 **316초**입니다. 12월 8일의 506초는 서버 4대를 쓴 별도 시험입니다.

학교 계정이 없어도 원본에서 계산을 다시 해 볼 수 있습니다. 압축을 푼 학번 폴더나 저장소 루트에서 다음 명령을 실행하세요. Python 3.12 또는 3.13만 있으면 됩니다.

```bash
python scripts/check_rebuild.py
```

[검산 도구](scripts/check_rebuild.py)는 자원 수와 시간 순서를 확인한 뒤, 개별 요청을 정렬해 95%가 끝난 시점(p95)을 구합니다. 20건이면 19번째, 60건이면 57번째입니다. [보고서](docs/REPORT.pdf) 30쪽 표 28, DB 쓰기 기록과 대조하며 차이가 나면 중단합니다.

아래 Terraform 모의 검사는 자원 수와 포트 연결, 정책을 코드에서 확인합니다.

## 다시 검증하기

```bash
python -m pytest -q tests/unit
python scripts/record_dashboard_example.py --check
```

- [자동 검사 구성](.github/workflows/ci.yml)은 Terraform, TFLint, Trivy, Compose, 정책 검사와 Git 이력 검사, 컨테이너 빌드, 단위 시험과 PostgreSQL 통합 시험을 실행합니다. 클라우드 자원을 자동으로 생성하지 않습니다.
- [코드 검증 기록](evidence/ci_5c0bffb.log)과 [정적 분석 캡처](evidence/terraform_static_ci.png)는 커밋 `5c0bffb` 기준입니다. [실행 결과](https://github.com/Suya020504/modelport-lite/actions/runs/49088037116)에서 실제 검사 대상을 확인할 수 있습니다.
- 모의 계획은 별도의 실제 접속 설정이 없는 깨끗한 소스에서 실행합니다. Terraform 1.9.8 기준으로 `terraform/`에서 `terraform init -backend=false` 후 `terraform test`를 사용합니다. [테스트 코드](terraform/tests/topology.tftest.hcl)와 [계획 검사 코드](scripts/check_mock_plan.py)를 확인할 수 있습니다.
- 선택 검사인 `python scripts/audit_seed_design.py`는 Python Playwright와 Chrome이 설치된 환경에서 임시 서버를 사용합니다. 캡처와 [화면 점검 결과](evidence/seed_design_dom_audit.json)를 갱신하므로 별도 복사본에서 실행하세요.
- [클라우드 실험 스크립트](scripts/run_solidcloud_all.sh)는 전용 환경에서 서버 중단, 키 교체와 DB 승격을 포함합니다. [조건별 부하 시험](scripts/run_solidcloud_factorial.sh)은 실습용 캐시를 초기화합니다. 로컬 시연에는 필요하지 않습니다. 리눅스에서 셸 파일을 실행할 때는 저장소 루트에서 Bash로 호출합니다.

## 비용과 실제 도입 시 한계

직원 5,000명, 한 달 110만 건, 평균 1,200토큰을 가정했습니다. 캐시 적중률 35%, 남은 토큰 중 경량 모델 사용 비율 15%, 서버 고정비 202달러일 때 월 총비용은 약 2,441.38달러입니다. 직원 1명당 약 0.49달러입니다. 실제 청구 금액과는 구분해야 합니다. [계산 근거](docs/finops_analysis.md)

반대로 월 1만 건이라면 직접 이용할 때 36달러, 도입하면 222.36달러입니다. 월 186.36달러가 더 듭니다. 이 비교에는 추가 인건비와 기존에 유지하는 구독료를 넣지 않았습니다. [도입 판단 근거와 출처](docs/ADOPTION.md)를 확인할 수 있습니다.

이 실습은 부서별 접속 키를 사용합니다. 사내 도입 전에는 로그인과 문서 권한을 연결하고, 모델이 실제로 청구한 금액과 비교해야 합니다. 질문의 민감한 형식을 찾고 답변 일부를 가릴 수 있지만 문맥 속 영업비밀이나 파일 유출은 감지하지 못합니다.

[요구사항](docs/PRD.md) · [API 설명](app/gateway/README.md) · [원본 기록 읽는 법](evidence/README.md) · [오픈소스·라이선스](THIRD_PARTY.md)
