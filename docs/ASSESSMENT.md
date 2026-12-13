# 평가 기준별 근거 찾기

안내서 7쪽의 29개 세부 항목을 같은 순서로 정리했습니다. [보고서 PDF](REPORT.pdf)의 쪽수와 함께 코드·원본 수치·캡처를 연결했습니다. 배점은 안내서 기준입니다.

- [설치 없이 18개 사례 보기](../00_먼저_열기.html) · [시연 영상](demo.mp4) · [재실행 방법](VERIFICATION.md)
- [GitHub 자동 검사](https://github.com/Suya020504/modelport-lite/actions) · [공개 저장소](https://github.com/Suya020504/modelport-lite)
- 12월 9일 학교 클라우드, 12월 14일 로컬 시연, 월간 비용 가정을 구분했습니다. 실제 외부 자동 전환, 5대의 연속 재배포 시간, 30일 가용성은 확정하지 않았습니다.

## 1. 기획·요구사항 · 8점

| 세부 기준 | 배점 | 쪽 | 확인한 내용 | 근거 |
|---|---:|---|---|---|
| 문제와 사용자 | 2 | 1·2·18 | 직원은 거절 사유를, 팀장은 사용료를, 운영자는 장애를 확인합니다. 네 부서 화면과 다섯 요청에서 확인합니다. | [console_start.png](../evidence/console_start.png) · [request_path_local.log](../evidence/request_path_local.log) |
| 우선순위와 수치 목표 | 3 | 2·6·14 | 정보 보호를 우선하고 다음으로 비용 효율을 정했습니다. 합성 개인정보 330건에서 정상 답변은 0건입니다. | [s4_attack_output.log](../evidence/s4_attack_output.log) · [test_pipeline.py](../tests/unit/test_pipeline.py) |
| 규모 가정과 산정 근거 | 3 | 2·15·17 | 직원 5천 명 × 이용률 50% × 하루 20건 × 22일로 110만 건을 산정했습니다. 별도의 부하 실험과 구분합니다. | [analyze_finops.py](../scripts/analyze_finops.py) · [k6_open_model.json](../evidence/k6_open_model.json) |

## 2. 인프라 설계 · 20점

| 세부 기준 | 배점 | 쪽 | 확인한 내용 | 근거 |
|---|---:|---|---|---|
| 아키텍처·워크플로우와 구현 일치 | 4 | 3~5·13·22~26 | 요청·배포·대응을 코드와 대조했습니다. 외부 두 포트는 고정이고, 내부 가상 IP만 담당 서버가 바뀝니다. | [architecture-5vm.svg](../docs/diagrams/architecture-5vm.svg) · [network.tf](../terraform/network.tf) · [request-path.svg](../docs/diagrams/request-path.svg) · [deploy-steps.svg](../docs/diagrams/deploy-steps.svg) · [scenario-response.svg](../docs/diagrams/scenario-response.svg) |
| 이중화와 단일 장애점 제거 | 5 | 3·11~12·23 | 두 요청 서버 간 내부 전환과 대기 DB 승격을 확인했습니다. 외부 443 고정, 단일 모델·관측 서버, DB 수동 승격은 남습니다. | [s1_simultaneous_drill.log](../evidence/s1_simultaneous_drill.log) · [pg_replication_failover.log](../evidence/pg_replication_failover.log) · [keepalived.conf.tmpl](../config/keepalived/keepalived.conf.tmpl) |
| 부하 분산·확장·캐시 | 5 | 4·8·25 | Nginx가 두 앱에 요청을 나누고 Redis가 부서별로 답변을 보관합니다. 확장과 캐시 유무를 네 조건으로 나눴습니다. | [nginx.conf](../config/nginx/nginx.conf) · [w13_factorial_2x2.log](../evidence/w13_factorial_2x2.log) · [w05_cache_miss_vs_hit.log](../evidence/w05_cache_miss_vs_hit.log) |
| 네트워크·접근 경로 분리 | 3 | 3·6·23 | 사용자용 포트, 관리자 VPN과 SSH 접근, DB와 캐시의 내부망 접근을 분리했습니다. | [network.tf](../terraform/network.tf) · [vm_hardening_ufw_sshd.log](../evidence/vm_hardening_ufw_sshd.log) |
| 대안과 트레이드오프 | 3 | 2~4·12 | 예산 확인이 불가능하면 거절하고 답변 저장소만 멈추면 우회합니다. 비용과 가용성의 우선순위에 따라 다르게 처리했습니다. | [ADR.md](../docs/ADR.md) · [s1_app_redis_drill.log](../evidence/s1_app_redis_drill.log) · [casebook.json](../evidence/casebook.json) |

## 3. 구축·재현성 · 12점

| 세부 기준 | 배점 | 쪽 | 확인한 내용 | 근거 |
|---|---:|---|---|---|
| 서비스 동작 | 4 | 18·20·27 | 사내 앱과 같은 별도 프로그램에서 호출하고 결과와 비용을 기록했습니다. 저장한 18개 사례와 직접 실행 경로를 모두 제공합니다. | [00_먼저_열기.html](../00_먼저_열기.html) · [demo.mp4](../docs/demo.mp4) · [verify_casebook.py](../scripts/verify_casebook.py) |
| Terraform 배포와 삭제 후 재생성 | 5 | 5·21 | 실제 4대는 삭제 후 다시 만들었습니다. 5대는 확장·재계획·삭제를 따로 확인했고, 두 차례 재생성 비교는 모의 공급자로만 진행했습니다. | [terraform_repro_rto.log](../evidence/4vm_baseline_archive/terraform_repro_rto.log) · [terraform_apply.log](../evidence/terraform_apply.log) · [terraform_plan_nochange.log](../evidence/terraform_plan_nochange.log) · [terraform_destroy_5vm.log](../evidence/terraform_destroy_5vm.log) · [terraform_mock_cycles.json](../evidence/terraform_mock_cycles.json) |
| fmt·validate 통과와 변수 분리 | 3 | 5·7·21 | 형식과 유효성 확인 단계, 입력 변수와 출력 파일을 함께 확인합니다. | [variables.tf](../terraform/variables.tf) · [outputs.tf](../terraform/outputs.tf) · [terraform_static_ci.png](../evidence/terraform_static_ci.png) |

## 4. 검증·수치 · 15점

| 세부 기준 | 배점 | 쪽 | 확인한 내용 | 근거 |
|---|---:|---|---|---|
| 부하 테스트와 병목 분석 | 5 | 8~10·25 | 단계별 부하와 CPU 한도별 실험을 구분했습니다. 캐시 적중률 100% 조건에서 CPU 제한을 바꿨습니다. | [k6_baseline.json](../evidence/k6_baseline.json) · [k6_improved.json](../evidence/k6_improved.json) · [w13_cpu_throttling.log](../evidence/w13_cpu_throttling.log) |
| 장애 주입과 페일오버 측정 | 4 | 11~12·29 | 복합 장애에서 채팅 881/905건 성공, DB 승격 4초와 첫 쓰기 12초를 확인했습니다. VIP 소유권 전환 완료 시점은 미측정입니다. | [s1_simultaneous_k6.json](../evidence/s1_simultaneous_k6.json) · [pg_replication_failover.log](../evidence/pg_replication_failover.log) |
| SLI·SLO 정의와 달성 여부 | 3 | 9·11·29 | 단기 지연 목표 달성, 복합 장애 성공률 목표 미달, 별도 로컬 5분 구간 달성을 나눴습니다. 30일 가용성은 판정을 보류했습니다. | [alerts.yml](../config/prometheus/alerts.yml) · [service_window.json](../evidence/service_window.json) · [test_comparison_evidence.py](../tests/unit/test_comparison_evidence.py) |
| 백업·복구와 RPO·RTO | 3 | 12 | 사고 시점과 백업 시점 차이 3초, 별도 DB 복원 2초를 확인했습니다. 테이블 5개의 행 수와 해시를 대조했습니다. | [s1_backup_restore.log](../evidence/s1_backup_restore.log) · [backup.sh](../scripts/backup.sh) · [restore.sh](../scripts/restore.sh) |

## 5. 보안·DevSecOps · 10점

| 세부 기준 | 배점 | 쪽 | 확인한 내용 | 근거 |
|---|---:|---|---|---|
| 접근 제어·최소 권한·네트워크 분리 | 3 | 6·14·27 | 서버 접근 제한, DB 앱 계정의 감사 로그 삭제 거부, 부서와 관리자 권한 차이를 검증했습니다. 내부 평문 구간은 남습니다. | [02-app-role.sh](../app/gateway/sql/02-app-role.sh) · [test_postgres_concurrency.py](../tests/integration/test_postgres_concurrency.py) · [vm_hardening_ufw_sshd.log](../evidence/vm_hardening_ufw_sshd.log) · [test_metering.py](../tests/unit/test_metering.py) |
| Terraform 정적 분석과 조치 | 3 | 7 | 검사 대상이 비었던 이전 기록과 수정한 스캐너·Compose 검사 경로, 실제 검사 결과를 대조합니다. | [ci_cb69320.log](../evidence/ci_cb69320.log) · [ci_5c0bffb.log](../evidence/ci_5c0bffb.log) · [trivy_log_excerpt.png](../evidence/trivy_log_excerpt.png) |
| 정책 검사 또는 파이프라인 | 2 | 7 | 정상 계획의 검사 8개 통과와 위반 예시에서 의도한 실패 5개를 확인합니다. | [terraform.rego](../policy/terraform.rego) · [ci.yml](../.github/workflows/ci.yml) · [check_mock_plan.py](../scripts/check_mock_plan.py) |
| 시크릿 관리와 라이선스 | 2 | 7·21 | 공개 이력의 비밀정보 검사와 제출 파일 검사, 직접 사용한 의존성의 버전·출처·조건을 기록했습니다. | [package_submission.ps1](../scripts/package_submission.ps1) · [THIRD_PARTY.md](../THIRD_PARTY.md) · [LUCIDE-LICENSE.txt](../docs/licenses/LUCIDE-LICENSE.txt) |

## 6. AI 활용 · 8점

| 세부 기준 | 배점 | 쪽 | 확인한 내용 | 근거 |
|---|---:|---|---|---|
| 활용 범위·사전 설계·지침 | 2 | 16 | 개발 시작 시 정한 요청 처리 순서, 예산 보호, 역할과 확인 조건을 남겼습니다. | [SPEC.md](../SPEC.md) · [CLAUDE.md](../CLAUDE.md) · [ai-log.md](../ai-log.md) |
| AI 결과를 확인한 방법 | 3 | 16·24 | 권한, 한도, 동작 경로, 같은 결과의 재표시와 지연 응답을 코드와 브라우저에서 대조했습니다. | [audit_seed_design.py](../scripts/audit_seed_design.py) · [seed_design_dom_audit.json](../evidence/seed_design_dom_audit.json) |
| AI 오류 분석 2건 이상 | 3 | 16·27 | 개인정보 검출과 요청 번호 충돌 혼동, 늦은 응답 표시, 정책 검사 개수 오기를 수정하고 재시험했습니다. | [ai-log.md](../ai-log.md) · [test_redteam_hardening.py](../tests/unit/test_redteam_hardening.py) · [test_offline_walkthrough.py](../tests/unit/test_offline_walkthrough.py) |

## 7. 창의·상용화 · 7점

| 세부 기준 | 배점 | 쪽 | 확인한 내용 | 근거 |
|---|---:|---|---|---|
| 문제 선택과 차별점 | 2 | 18~19 | 동일한 팀에 한정한 답변 재사용과 동시 요청의 사전 예산 예약을 구현했습니다. 도입이 불필요한 조건도 비교했습니다. | [ADOPTION.md](../docs/ADOPTION.md) · [main.py](../app/gateway/main.py) · [request_path_local.log](../evidence/request_path_local.log) |
| 월 비용과 사용자당 비용 | 3 | 15·19 | 월 110만 건 가정에서 2,441.38달러, 직원 1인당 0.49달러입니다. 월 1만 건이면 직접 사용보다 비쌉니다. | [finops_analysis.md](../docs/finops_analysis.md) · [analyze_finops.py](../scripts/analyze_finops.py) |
| 규모 확대와 위험 | 2 | 17 | 10배 확대 가정, DB 잠금·캐시·접속 경로와 관측 병목을 나눴습니다. 3대 확장 계획은 적용하지 않았습니다. | [terraform_scale_preview.log](../evidence/terraform_scale_preview.log) · [w02_vm_resource_peaks.log](../evidence/w02_vm_resource_peaks.log) · [test_postgres_concurrency.py](../tests/integration/test_postgres_concurrency.py) |

## 8. 시나리오 대응 · 20점

| 세부 기준 | 배점 | 쪽 | 확인한 내용 | 근거 |
|---|---:|---|---|---|
| 상황 설정과 대응 목표 | 4 | 11~14 | S1의 정상 답변 비율과 지연, S4의 경보 시간과 키 교체 목표를 먼저 정했습니다. | [S1_failover_postmortem.md](../scenarios/S1_failover_postmortem.md) · [S4_security_postmortem.md](../scenarios/S4_security_postmortem.md) |
| 타임라인·로그·캡처 | 6 | 11~14 | 가상 IP 담당 서버 변경과 모델 전환, 인증 실패와 개인정보 차단 경보의 시각을 기록했습니다. | [s1_simultaneous_drill.log](../evidence/s1_simultaneous_drill.log) · [s4_alert_transitions.log](../evidence/s4_alert_transitions.log) · [grafana_ax_portal_security.png](../evidence/grafana_ax_portal_security.png) · [s4_attack_output.log](../evidence/s4_attack_output.log) |
| 개선 설계와 전후 수치 비교 | 6 | 11·13·29 | 학교 시험의 서로 다른 관측 조건을 공개했습니다. 추가로 같은 장애에서 접속 경로 20쌍, 모델과 키 교체 전후 조건별 20건씩 비교했습니다. | [edge_paths.json](../evidence/edge_paths.json) · [service_window.json](../evidence/service_window.json) · [compare_edge_paths.py](../scripts/compare_edge_paths.py) · [verify_service_window.py](../scripts/verify_service_window.py) |
| 포스트모템 | 4 | 17·29 | 원인과 미확정 부분, 후속 작업, 담당과 완료 기준, 원본 근거를 시나리오별로 나눴습니다. | [S1_failover_postmortem.md](../scenarios/S1_failover_postmortem.md) · [S4_security_postmortem.md](../scenarios/S4_security_postmortem.md) |

## 재현 기록

- [로컬 300건과 조건별 20건](../evidence/service_window.json)에서 `samples`는 순서·시작 초·주력 장애 여부·HTTP 상태·왕복 시간(ms)·모델 전환 여부입니다. 매초 응답이 완료된 뒤 대기하므로 제시한 부하에서 한 요청이 1초를 넘지 않았는지도 확인했습니다.
- [같은 장애에서 두 접속 방법 비교](../evidence/edge_paths.json)에서 첫 주소의 연결 실패는 HTTP 응답이 없으므로 `null`로 표시했습니다. 대체 주소 시도는 클라이언트의 선택이며 외부 네트워크 자동 전환은 아닙니다.
- [로컬 모의 공급자](../tests/terraform/rebuild.tftest.hcl)로 두 번의 독립 생성·정리를 확인했습니다. [두 차례 결과](../evidence/terraform_mock_cycles.json)의 해시는 정렬한 자원 이름에만 적용합니다. ID, 실제 배포 성공, 복구 시간의 일치를 뜻하지 않습니다.
