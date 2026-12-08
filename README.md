# ModelPort Lite — Enterprise AI Budget Efficiency (FinOps) & Security Gateway

> **2026-2 단국대학교 「인프라 설계 및 구축」 최종 과제**  
> 기업 전사 AI 도입 시 발생하는 **예산 폭주(FinOps) · 개인정보(PII) 유출 · 서버/모델 장애**를 3계층 IaC 인프라(Solid Cloud 4-VM)에서 통제하고 정량 수치로 검증한 AX 운영 포털 프로젝트입니다.  
> *(※ 모든 데이터·부서·API 키·토큰 단가는 100% 합성/모의 값이며, 실제 개인정보나 유료 LLM 과금 정보는 포함하지 않습니다.)*

---

## 1. 아키텍처 한눈에 보기 (Solid Cloud 4-VM · `5 vCPU / 10 GiB`)

![Solid Cloud 4-VM 3계층 아키텍처](docs/diagrams/architecture-4vm.svg)

### 고정 5단계 요청 파이프라인 (`POST /v1/chat/completions`)

![ModelPort Lite 5단계 검문소 파이프라인](docs/diagrams/pipeline-5step.svg)

1. **부서 API 키 인증 (SHA-256)** — 유출·폐기 키 즉시 `401` 차단
2. **PII 정규식 가드레일 (캐시 선행)** — 주민번호·전화·이메일·카드·키 패턴 탐지 시 원문 미저장 + `422` 차단
3. **Redis 정확일치 프롬프트 캐시** — `mp:v1:{dept}:{model}:{policy_ver}:{sha256}` 적중 시 모의 비용 `$0` 즉시 반환 (Redis 장애 시 우회하여 `200` 유지)
4. **PostgreSQL 동시성 안전 예산 예약** — `SELECT ... FOR UPDATE` 트랜잭션 락으로 동시 요청 초과 승인 방지(`429`), DB 장애 시 Fail-Closed(`503`)
5. **업스트림 호출 & 자동 폴백** — `mock-frontier`(1.5s) 장애(503/타임아웃) 시 `mock-sllm`으로 1회 자동 폴백 + 비용 정산·감사로그(append-only) 기록

### DevSecOps CI · Policy as Code · AIOps 흐름

![DevSecOps CI/CD 및 AIOps 흐름](docs/diagrams/devsecops-cicd.svg)

---

## 2. 현재 검증 현황 (로컬 & DevSecOps 게이트)

| 항목 | 상태 | 검증 결과 |
|---|---|---|
| GitHub Actions DevSecOps CI | ✅ 통과 | [Run #47882152244](https://github.com/Suya020504/modelport-lite/actions/runs/47882152244) — `Gitleaks` (**0 leaks**), `Terraform fmt/validate`, `TFLint`, `Trivy v0.35.0`, **OPA Conftest** (`valid` 6/6 통과 + `violation` 5/5 차단), `pytest` (**52/52 PASS**) |
| 단위·동시성·보안 테스트 | ✅ 통과 | `python -m pytest -v` → **52 passed / 0 failed** (20스레드 예산 불변식, PII 7종 원문 미저장, 폴백, 키 로테이션, 엄격한 CSP 콘솔 인라인 `style` 0건 포함) |
| 정적 분석 · 콘솔 실증 · 보고서 | ✅ 완료 | `trivy config app/` (**0 misconfigs**), `promtool` (**18 rules PASS**), `nginx -t` (**OK**), `pglast` (**SQL 16문장 OK**), `sloplint` (**0 FAIL**), 8장 [`docs/REPORT.md`](docs/REPORT.md) & [`docs/REPORT.pdf`](docs/REPORT.pdf) 생성 |
| Solid Cloud 4-VM IaC 배포 | ✅ 프로비저닝 완료 | `terraform apply` **10/10 리소스 실생성** (`mp-32227609-net`, NAT `10.0.1.95`, 4-VM `5 vCPU / 10 GiB`, VPN Ingress · Whitelist Egress) |
| Solid Cloud 라이브 실측 | ⏳ OpenVPN 연결 후 실행 | `./scripts/run_solidcloud_all.sh` 일괄 실행(k6 OFF vs ON, S1 1초 `curl`, S4 공격/로테이션, `pg_dump` RPO/RTO) + `destroy → apply` RTO 실측 후 최종 수치 반영 |

---

## 3. 빠른 실행 방법

### 로컬 테스트 실행
```bash
pip install -r app/gateway/requirements.txt -r tests/requirements.txt
python -m pytest -v
```

### FinOps 비용 효율화 민감도 분석
```bash
python scripts/analyze_finops.py --out docs/finops_analysis.md
# 실측 k6 요약 JSON 반영 시:
python scripts/analyze_finops.py --baseline evidence/k6_baseline.json --improved evidence/k6_improved.json --out docs/finops_analysis.md
```

### Solid Cloud Terraform 배포 (OpenVPN 연결 후 Git Bash 권장)
```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars   # 실제 키 입력 (.gitignore 보호)
terraform init
terraform fmt -check -recursive
terraform validate
terraform plan -out=tf.plan
terraform show -json tf.plan > tfplan.json
conftest test tfplan.json -p ../policy/
terraform apply tf.plan
```

---

## 4. 저장소 구조
```text
modelport-lite/
├─ README.md · SPEC.md · CLAUDE.md · AGENTS.md · ai-log.md · THIRD_PARTY.md
├─ .claude/settings.json        # W14 AIOps 하네스 (deny → ask → allow)
├─ .github/workflows/ci.yml     # fmt · validate · tflint · trivy · conftest · gitleaks · pytest
├─ terraform/                   # Solid Cloud CloudStack ~> 0.5.0 4-VM 모듈 + cloud-init + UFW
├─ policy/                      # OPA Conftest 정책(terraform.rego) + 정상/위반 픽스처
├─ app/                         # FastAPI Gateway (5단계 파이프라인 + 콘솔) & Mock LLM 2종
├─ config/                      # Nginx(TLS/LB) · Keepalived · Prometheus 알림 · Grafana AX 포털
├─ docker-compose*.yml          # 로컬 통합 + VM별(edge/data/ops) host-network Compose
├─ scripts/                     # deploy_to_vms.sh · run_solidcloud_all.sh · backup/restore.sh · build_report_pdf.py · package_submission.ps1
├─ tests/                       # pytest 52건 · promtool 알림 테스트 · k6 부하 & S4 공격 스크립트
├─ docs/                        # REPORT.md · REPORT.pdf (17p) · finops_analysis.md · diagrams/ · prototypes/
├─ scenarios/                   # S1(장애) · S4(보안사고) W14 7섹션·원인 3분류 포스트모템
└─ evidence/                    # 마스킹된 콘솔 캡처 · CI/OPA 로그 · Solid Cloud 실측 증빙
```
