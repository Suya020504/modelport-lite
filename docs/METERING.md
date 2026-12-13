# 부서별 토큰과 비용 연동

회사 앱이 이 창구를 거치면 답변을 받을 때마다 부서별로 사용량을 기록합니다. 회사가 이미 다른 앱에서 쓰는 AI의 사용료는 공급사 보고서를 따로 조회합니다. **두 자료가 같은 요청을 포함할 수 있어 합산하지 않습니다.**

## 먼저 확인할 화면

1. 저장소 루트에서 `python scripts/run_live_local.py --demo --live-fx`를 실행하고 [대시보드](http://127.0.0.1:8000/)를 엽니다. 인터넷을 쓰는 부분은 달러와 원화의 공개 환율 조회입니다. 모의 AI는 로컬에서 실행합니다.
2. **토큰**을 눌러 부서별로 AI가 읽고 쓴 분량을 비교합니다. **요금 내역**에서 입력과 출력, 새로운 질문을 처리한 비용과 재사용 절감 추정액을 구분합니다.
3. **기능 시연 → 같은 질문 두 번 보내기**를 실행합니다. **이번 시연**에서는 답변이 두 건이지만 두 번째에 새로 사용한 모델 토큰은 0개입니다.
4. **이번 달**은 인증된 부서의 기록입니다. 실습 관리자 키로 연결하면 실습용 네 부서가 보입니다. 회사 계정에는 연결하지 않습니다.
5. 인터넷 없이 비교하려면 `--live-fx`를 빼고 실행합니다. 오프라인 실습에만 1달러당 1,400원을 적용합니다. 공개 환율을 받지 못하면 고정값으로 조용히 바꾸지 않습니다.

## 숫자가 달라지는 이유

| 화면 | 어디에서 온 값인가 | 언제 바뀌나 |
|---|---|---|
| 실습 예시 | 로컬 모의 AI에 보낸 가상 부서 4곳의 요청 161건 | [예시를 다시 생성](../scripts/record_dashboard_example.py)할 때 |
| 이번 시연 | 이 페이지에서 직접 보낸 요청 | 처리 직후. 페이지를 다시 열면 초기화 |
| 이번 달 | 부서별로 저장한 실제 처리 기록. 모의 서버라면 모의 단가 | 요청 후와 활성 화면에서 15초 간격. 월 경계는 UTC 1일 0시 |
| 원화 환산 | 조회 시점의 달러 환산액. 원래 비용 기록은 달러로 유지 | 활성 화면에서 1분마다 확인. 요금 내역에서 직접 갱신 가능 |
| 회사 계정 보고서 | 연결한 프로젝트와 워크스페이스의 월 누계. 공급사가 집계한 항목만 포함 | 서버에서 시작 시와 5분 간격으로 확인. 공급사 반영 지연은 별도 |

같은 달러 원가라도 조회할 때 환율이 바뀌면 원화 표시가 달라집니다. 원화는 결제 당시 카드 청구액이나 세금계산서의 금액과 다를 수 있습니다. 환율 API가 실패하면 이전 값의 기준일을 표시하고, 이전 값이 없으면 달러로 표시합니다. 실제 환율 요청이 동시에 몰리면 하나로 묶습니다.

## 회사 계정을 연결하려면

실습 서버의 `--demo` 옵션에서는 회사 요금 조회와 유료 AI를 켤 수 없습니다. 회사에서는 별도 서버에서 권한이 있는 운영자가 설정을 주입합니다. 공급사별로 프로젝트 또는 워크스페이스를 부서에 연결합니다. 한 부서에 여러 개를 연결할 수 있지만 하나를 두 부서로 나누지 않습니다. 여러 부서가 한 프로젝트를 공유하면 부서별 식별자를 먼저 분리해야 합니다.

| 서버 설정 | 용도 |
|---|---|
| `ADMIN_KEY` | 이 대시보드의 전체 부서 조회 권한. 공급사 키와 별도로 설정 |
| `METER_OPENAI_PROJECTS` | OpenAI 프로젝트 ID와 부서의 대응표 |
| `METER_OPENAI_ADMIN_KEY` | 조직 사용량과 비용을 조회할 권한이 있는 OpenAI Admin API 자격 증명 |
| `METER_ANTHROPIC_WORKSPACES` | Claude Console 워크스페이스 ID와 부서의 대응표 |
| `METER_ANTHROPIC_ADMIN_KEY` | 해당 조직의 Claude Console Analytics 조회용 관리자 자격 증명 |
| `METER_FX` | 일반 서버 기본값 `frankfurter`. 계약된 시세 서비스가 있으면 `twelvedata`, 수업용 고정값은 `offline` |
| `METER_TWELVE_KEY` | Twelve Data 방식을 선택한 경우에만 필요한 서버용 키 |

아래는 가상의 연결 예시입니다. 키 원문은 예시나 매핑에 들어가지 않습니다.

```json
{
  "proj_marketing": {"dept": "mkt", "purpose": "images"},
  "proj_finance_docs": {"dept": "fin", "purpose": "documents"},
  "proj_dev": "dev"
}
```

Claude Console 대응표는 같은 형식에서 왼쪽 식별자를 워크스페이스 ID로 바꿉니다. 현재 부서 코드는 마케팅팀 `mkt`, 개발팀 `dev`, 재무팀 `fin`, 인사팀 `hr`입니다. 용도는 `general`, `documents`, `generation`, `images`, `audio`, `search` 중 하나입니다. 전용 프로젝트가 없으면 `general`로 둡니다.

- 권한 있는 담당자가 서버의 비밀 관리 도구에서 필요한 값을 주입합니다. 브라우저에는 이 서비스의 관리자 키만 입력합니다. 실제 값은 코드, 대화, 제출물에 넣지 않습니다.
- 이미 배포한 PostgreSQL에는 기존 데이터 보존을 확인한 다음 관리자 권한으로 [초기화 SQL](../app/gateway/sql/init.sql)의 `ALTER TABLE audit_logs` 부분만 먼저 적용합니다. 신규 설치는 초기화 과정에 포함됩니다. 기존 SQLite는 추가 열을 자동으로 만듭니다.
- 운영자가 부서 매핑과 권한을 설정하고 기존 DB·캐시 설정으로 게이트웨이를 시작하면 서버가 읽기 전용 API를 조회합니다. 일반 진입점은 `python -m uvicorn --factory app.gateway.main:create_app --host 127.0.0.1 --port 8000`입니다. 연결한 공급사 하나에 오류가 생기면 그 공급사의 상태를 표시하고 전체 합계를 숨깁니다.
- `UPSTREAM_MODE`는 새 답변을 만들 때 쓸 모델 선택입니다. 회사 계정의 기존 비용을 조회하려고 유료 모델로 질문을 보낼 필요는 없습니다. 수업용 접속 키와 가상 부서는 실제 업무에 그대로 쓰지 않습니다.
- 이 수업 환경에서는 공급사 계정의 권한 승인, 실사용 청구서 대조, 회사 로그인과 문서 권한 연동을 수행하지 않았습니다. 청구 항목을 받더라도 조직의 모든 개인 구독과 외부 서비스가 자동으로 들어오지는 않습니다.

## PDF, 이미지 생성과 그 밖의 업무

**PDF 읽기**에서 모델이 읽은 글과 이미지가 이미 입력 토큰에 포함될 수 있습니다. 그래서 파일 수에 임의의 요금을 곱해 더하지 않습니다. 문서 전용 프로젝트를 지정하면 해당 비용을 ‘이 중 PDF·문서 전용’에 표시합니다. 모델 요청 횟수는 파일 수와 다릅니다. 일반 채팅과 문서 처리가 섞인 경우 개별 PDF 비용은 확정하지 않습니다. [OpenAI 파일 입력](https://developers.openai.com/api/docs/guides/file-inputs) · [Claude PDF 지원](https://platform.claude.com/docs/en/build-with-claude/pdf-support)

**이미지 생성과 도구 사용**은 공급사 비용 항목의 이름이나 유형을 기준으로 모델 토큰, 이미지, 음성·영상, 검색, 파일 저장, 코드 실행, 검색용 변환, 미분류로 나눕니다. OpenAI가 별도로 제공하는 생성 이미지 수와 검색용 변환 토큰은 보조 수치입니다. 생성한 장수만으로 단가를 추측하지 않습니다. Claude 비용은 센트 단위를 달러로 변환합니다. 부서 기준 합계와 업무 용도별 부분 합계는 같은 금액의 다른 분류입니다.

현재 질문 입력창은 텍스트용입니다. 이 연동은 별도 업무 도구에서 발생한 비용을 확인하기 위한 기능입니다. 첨부 파일을 대신 열거나 문서 속 기밀을 검사하지 않습니다.

## 수업에서 배운 내용과 연결

- **5주차** 비용을 부서에 귀속하고 재사용 효과를 구분합니다. 이 창구의 재사용은 새 모델 호출이 없고, 공급사 캐시가 적용된 요청은 해당 공급사의 입력 토큰 규칙을 따릅니다.
- **6·13주차** 응답을 받을 때 사용량과 비용 추정치를 기록하고, Prometheus의 `modelport_tokens_total` 및 `modelport_token_estimate_usd_total`로 확인합니다. 공급사 조회 오류를 서비스 전체 장애로 처리하지 않습니다.
- **7·14주차** 부서와 관리자 권한을 구분합니다. 이전 월의 자료를 새달 자료에 섞지 않고, 연결을 해제하면 화면에서 공급사 내역을 비웁니다. 공급사 조회는 모델 요청을 보내거나 예산을 변경하지 않습니다.

## 직접 확인한 범위와 근거

[브라우저 자동 갱신 시험](../scripts/verify_usage_sync.py)은 Python Playwright와 Chrome이 있는 환경에서 `python scripts/verify_usage_sync.py --live-fx`로 실행합니다. 회사 API 키 없이 별도 프로그램에서 요청을 보냅니다. [실행 기록](../evidence/meter_fx_live.json)과 [환율·토큰 화면](../evidence/meter_fx_live.png)에서 확인할 수 있습니다. [공급사 연동 시험](../tests/unit/test_metering.py)은 합성 응답을 사용합니다. 검증 값은 실제 기업의 지출액이 아닙니다.

[OpenAI 사용량](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/completions), [이미지 사용량](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/images)과 [조직 비용](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs)은 프로젝트별로 읽습니다. [Claude Usage and Cost Analytics](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api)는 워크스페이스별로 조회합니다. 이 베타 API는 일반적으로 수 시간 뒤 갱신되며 최대 24시간이 걸릴 수 있습니다. 워크스페이스 값이 없는 계약 유형에서는 이 부서 매핑을 사용할 수 없습니다.

[Frankfurter](https://frankfurter.dev/)는 최신 공개 기준환율을 제공합니다. 장중 실시간 호가가 아닙니다. [Twelve Data](https://twelvedata.com/docs)는 계약 범위에 따라 통화쌍 시세와 해당 시각을 제공합니다. Twelve Data의 실제 계정 시세는 검증하지 않았습니다. 자료 확인일은 2026년 12월 14일입니다.
