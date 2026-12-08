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
| GitHub Actions DevSecOps CI | ✅ 통과 | `Gitleaks` (**0 leaks**), `Terraform fmt/validate`, `TFLint`, `Trivy v0.35.0`, **OPA Conftest** (`valid` 6/6 통과 + `violation` 5/5 차단), `pytest` (**52/52 PASS**) |
| Solid Cloud 4-VM IaC & 재현성 | ✅ 실측 완료 | `terraform destroy` (**38s**, `expunge=true`) → `apply` (**85s**, 10/10) → 4-VM `cloud-init` (**262s**, 4/4 `done`) → `deploy` `/readyz 200` (**159s**) = **Cold RTO `506s` (8m 26s)** · 최종 `destroy` (**36s**) |
| k6 부하 & FinOps 실측 | ✅ 실측 완료 | Baseline(단일·캐시 OFF) vs Improved(2노드·Redis ON): **`28.94 → 32.55 RPS (+12.5%)`**, 평균 지연 **`379.5 → 257.4ms (-32.2%)`**, 캐시 적중률 **`33.67%`**, 오류율 **`0.00%`**, 모의 단가 **`$0.000238 → $0.000170 (-28.6%)`** |
| S1(장애) · S4(보안) · 백업/복원 | ✅ 실측 완료 | S1 Keepalived VIP 전환 **`2s`** (`curl 000→200`), `frontier 503 → sllm` 자동 폴백 `200`, Redis 중단 `BYPASS 200` · S4 키 교체 **`< 1s`** (`355/355` 구 키 `401`, PII 원문 저장 `0건`, Egress TCP 25 차단) · W14 백업/복원 **`RPO 2s / RTO 2s`** (변조 `exit 2`) |
| 최종 보고서 & AX 포털 증빙 | ✅ 완료 | [`docs/REPORT.md`](docs/REPORT.md) & [`docs/REPORT.pdf`](docs/REPORT.pdf) (1:1 일치), Grafana 32패널 실캡처 3종 + AX 콘솔 실캡처 2종 + `evidence/` 원본 로그 10종 |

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
├─ docs/                        # REPORT.md · REPORT.pdf (18p) · finops_analysis.md · diagrams/ · prototypes/
├─ scenarios/                   # S1(장애) · S4(보안사고) W14 7섹션·원인 3분류 포스트모템
└─ evidence/                    # 마스킹된 콘솔 캡처 · CI/OPA 로그 · Solid Cloud 실측 증빙
```
