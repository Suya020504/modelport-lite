# 실험 자료 읽는 법

[18개 사례와 30쌍 측정](casebook.json)은 모의 서버를 이용한 별도 로컬 시험입니다. [판정 기준과 재실행 조건](../docs/VERIFICATION.md)을 함께 보세요. [부서별 대시보드](console_start.png)의 161건, [동시 요청 시험](console_team_detail.png)의 30건, 시연 영상은 서로 다른 실행이라 수치를 합치지 않습니다.

경로는 이 폴더를 기준으로 적었습니다. 12월 9일 실습에서 기록한 이름과 파일명은 그대로 뒀습니다. **Suya AI Desk**가 제출용 서비스 이름이며 저장소 이름과 코드에서는 `modelport`를 식별자로 씁니다.

| 자료가 만들어진 환경 | 어떤 자료인가 | 해석할 때 주의할 점 |
|---|---|---|
| 12월 8일 Solid Cloud | [네 대 구성의 재구축 기록](4vm_baseline_archive/terraform_repro_rto.log) | 기존 자원 삭제 38초와 삭제 완료 이후 506초를 구분합니다. 이 폴더 최상단의 `terraform_repro_rto.log`도 같은 네 대 실험의 기록입니다. |
| 12월 9일 Solid Cloud | [다섯 대 적용](terraform_apply.log), [재계획](terraform_plan_nochange.log), [정리](terraform_destroy_5vm.log) | 기존 5개 자원을 확인하고 6개를 추가한 뒤 11개를 정리했습니다. 다섯 대를 빈 상태에서 재생성한 소요 시간은 없습니다. |
| 12월 9일 Solid Cloud | [서버 부하](w02_vm_resource_peaks.log), [같은 질문 세 번](w05_cache_miss_vs_hit.log), [네 가지 부하 조건](w13_factorial_2x2.log) | 3분간 관찰한 최댓값, 개별 요청 시간과 75초 실험을 구분합니다. |
| 12월 9일 Solid Cloud | [복합 장애](s1_simultaneous_drill.log), [상태 확인](s1_curl_probe.log), [채팅](s1_simultaneous_k6.json) | 상태 점검 55회와 채팅 905건은 검사 경로와 종료 시각이 다릅니다. |
| 12월 9일 Solid Cloud | [키 교체](s4_attack_output.log), [감사 자료](s4_db_zero_raw_prompt.log), [경보](s4_alert_transitions.log) | 키 교체는 예약된 동작입니다. 인증 거부와 개인정보 검사에서 멈춘 건수는 분리했습니다. |
| 12월 9일 Solid Cloud | [대기 DB 전환](pg_replication_failover.log)과 [백업 복원](s1_backup_restore.log) | 첫 쓰기 성공 12초와 DB만 복원한 2초는 서로 다른 시험입니다. |
| 12월 14일 로컬 | [브라우저 검사](seed_design_dom_audit.json), [전체 화면](console_paper_report.png), [보고서 첫 화면](console_dashboard.png), [영상](../docs/demo.mp4) | 캡처와 영상은 실행을 나눠 진행했습니다. 응답 시간, 승인 건수와 사용 금액은 매번 달라질 수 있습니다. |
| 12월 13일 GitHub Actions | [개선 전](ci_cb69320.log), [개선 후](ci_5c0bffb.log), [자동 검사 단계](terraform_static_ci.png), [선별한 출력 화면](trivy_log_excerpt.png) | 커밋 `5c0bffb`에서 설정과 코드의 동작을 검증했습니다. 이후 보고서와 증빙 자료를 반영한 결과는 [최신 실행 기록](https://github.com/Suya020504/modelport-lite/actions)에서 확인합니다. |

## 주요 수치 재계산

- `k6_*.json`의 `metrics.http_req_duration.values`에서 `avg`, `med`, `p(95)`를 확인합니다. 성공한 요청만 볼 때는 `http_req_duration{expected_response:true}`를 사용합니다.
- `http_req_failed`는 실패 여부를 기록하는 지표입니다. S1에서 이 지표의 `rate`는 24 ÷ 905입니다. 채팅 성공률은 881 ÷ 905로 97.35%입니다.
- 앱 한 대에서 캐시를 켰을 때 평균 응답 시간의 감소율은 1 − 288.3028 ÷ 409.3567로 약 29.6%입니다. p95는 467.0986ms에서 461.9918ms로 약 5.11ms 줄었습니다.
- `k6_baseline.json`과 `k6_improved.json`의 `modelport_mock_cost_usd.values.avg`로 구한 요청당 비용 감소율은 약 31.0%입니다. 월 비용 예상은 [별도 계산](../docs/finops_analysis.md)입니다.
- `ci_opa_devsecops.txt`는 12월 8일의 초기 검사 기록입니다. 마지막 코드 검사에서는 경보·기록 규칙이 21개입니다. 정책 검증용 모의 계획은 클라우드에 접속하거나 변경을 적용하지 않습니다.

## 사용량을 확인한 경로

- [다섯 요청의 처리 결과](request_path_local.log)는 별도의 로컬 HTTP 시험입니다. 시연 화면과 다른 임시 저장소를 사용했으며, 인사팀 차단을 한 번에 확인하려고 이 시험에서만 한도를 0.000001달러로 정했습니다.
- [첫 화면](console_start.png)과 [보고서 그림 1](console_dashboard.png)은 가상 부서 4곳에서 모의 요청 161건을 처리한 예시입니다. [재현 스크립트](../scripts/record_dashboard_example.py)로 검증합니다. 이 기록은 월별 조회나 현재 페이지의 시연 기록에 더하지 않습니다.
- [기능 시연](console_paper_report.png), [한도 확인](console_graphite_live.png), [이번 달](console_ops_insights.png), [보고서 그림 12](console_month.png), [인사팀 상세](console_team_detail.png)는 별도 실행으로 기록했습니다. 원화는 1달러당 1,400원으로 가정한 예시입니다.
- [브라우저 검사 기록](seed_design_dom_audit.json)에는 밝은 화면과 어두운 화면, 좁은 화면에서의 잘림, 관리자 연결 해제 후 늦은 응답, 비용 비교와 다시 보기 검사가 담겨 있습니다. 접속 주소, 키, 개인 식별자는 기록하지 않습니다.

## 공개본의 식별 정보

`terraform_apply.log`와 `terraform_destroy_5vm.log`에서 자원 이름에 붙은 개인 식별 번호만 `REDACTED`로 바꿨습니다. 서버 구분, 시간, 자원 수와 작업 결과는 원본과 같습니다.

## 토큰 비용과 환율 검증

[자동 반영 기록](meter_fx_live.json)은 마케팅팀에서 새로 쓴 47토큰과 같은 질문 재사용 0토큰을 구분합니다. [공개 환율 화면](meter_fx_live.png)과 [공개 환율 대시보드](meter_overview_live.png)는 12월 13일 기준 달러당 1,324.73원을 적용했습니다. [재현 프로그램](../scripts/verify_usage_sync.py)은 별도 임시 서버를 사용합니다. 현재 환율과 화면 갱신까지 걸리는 시간은 매번 달라질 수 있습니다. 공급사 비용 연동은 모의 응답으로만 확인했습니다.

## 검증 범위가 다른 기록

[5분 관측과 키 교체 전후](service_window.json), [첫 주소 접속 실패 시험](edge_paths.json), [Terraform 모의 생성·정리](terraform_mock_cycles.json)는 12월 14일 별도 보완 시험입니다. 학교 클라우드의 실제 장애·배포 결과와 분리합니다.

12월 9일 감사 로그의 마케팅팀 422 합계는 시간 필터 없는 누적값입니다. 당시 외부 연결 실패를 표시한 `BLOCKED_OK`는 특정 방화벽이 막았다는 뜻으로 해석할 수 없습니다. 과거 기록은 보존했습니다. 변경한 재실행 스크립트는 외부 목적지 비교를 제외하고, 감사 로그는 누적값과 실행 전후의 UTC 시각으로 범위를 제한한 값으로 나눠 보여줍니다. 이 변경은 구문만 검사했고 클라우드에서 재실행하지 않았습니다.

## 실제 5대 재구축

12월 14일 학교에서 측정한 자료는 [solid_ha](solid_ha/)에 모았다. [실측 해설](../docs/REBUILD.md)은 이전 4대 실험 및 모의 계획 검사와 구분한다. 타임스탬프는 UTC이고 본문은 한국 시각이다. 시간은 실제 확인한 시점이다. [실험 중 개발팀 화면](solid_ha/fault-board.png)은 4건이 경량 모델로 넘어간 시점, [복구 후 화면](solid_ha/deployed-board.png)은 경량 모델 응답이 40건 누적된 시점이다. 두 화면은 같은 기록의 중간과 끝이므로 합산하지 않는다.
