# Suya AI Desk Design System Specification (Karrot SEED v3 Foundation Adaptation)

> **Upstream Foundation**: Karrot **SEED Design System v3** (`@seed-design/css`, Apache-2.0, `https://seed-design.io` / `https://github.com/daangn/seed-design`)  
> **Adaptation & Security Constraint**: Ported as a **Zero-CDN Static CSS Token Subset** to satisfy Suya AI Desk's strict hash-based Content Security Policy (`default-src 'none'`, `0` external network requests, `0` runtime `<style>` injections, `0` inline `style=""` attributes), with brand tokens overridden to **ModelPort Cobalt Blue** (full `Apache-2.0` / `ISC` license & non-affiliation notices in `THIRD_PARTY.md`).

---

## 1. 값 (Semantic Token Budget — Strict 12-Color / 7-Type / 4-Radius Cap)

AI 생성 UI 특유의 분포 수렴(크림색 배경 `#f6f6f4`/`#fafaf8`, 반픽셀 글자 크기 남발, 상태별 파스텔 배경·테두리 남발로 인한 26~54색 폭증)을 원천 차단하기 위해 **테마당 정확히 12개 시맨틱 색상 토큰, 7개 정적 글자 크기 토큰, 4개 모서리 반경 토큰**만 정의하고 `:root` 외부의 모든 하드코딩 색상·크기 리터럴을 금지한다.

### 1.1 Color Roles (12 Semantic Tokens per Theme)
| Token (`--seed-*`) | 역할 (Role) | Light Value (SEED Base) | Dark Value (SEED Base) |
|---|---|---|---|
| `--seed-bg-canvas` | 앱 캔버스 배경 (크림색 금지, 쿨 뉴트럴) | `#f3f4f5` (`gray-200`) | `#0e1014` (`canvas-dark`) |
| `--seed-bg-layer` | 기본 카드·패널 표면 & 브랜드 솔리드 위 텍스트(라이트) | `#ffffff` (`gray-00`) | `#16171b` (`gray-100`) |
| `--seed-bg-subtle` | 보조 표면·입력창·배지 공통 바탕 | `#f7f8f9` (`gray-100`) | `#1d2025` (`gray-200`) |
| `--seed-stroke-neutral` | 패널·입력창·표·배지 공통 경계선 | `#dcdee3` (`gray-400`) | `#2b2e35` (`gray-300`) |
| `--seed-fg-neutral` | 기본 본문·제목·핵심 수치 전경 | `#1a1c20` (`gray-1000`) | `#f3f4f5` (`gray-1000`) |
| `--seed-fg-muted` | 보조 설명·메타데이터·비활성 전경 | `#555d6d` (`gray-800`) | `#b0b3ba` (`gray-700`) |
| `--seed-brand-solid` | **ModelPort 브랜드 오버라이드** (주요 CTA·선택 탭·포커스 링) | `#135fcd` (`blue-800`, AA `6.1:1`) | `#41a2f9` (`blue-700`, AA `7.4:1`) |
| `--seed-brand-weak` | 선택/활성 약한 배경 강조 | `#eff6ff` (`blue-100`) | `#1e3352` (`blue-200`) |
| `--seed-positive` | 정상·캐시 적중·검증 통과 전경/아이콘 | `#00745f` (`green-800`, AA `5.6:1`) | `#35ce9a` (`green-800`, AA `9.1:1`) |
| `--seed-warning` | 주의·예산 Soft-Cap·폴백·대기 전경/아이콘 | `#785806` (`yellow-900`, AA `6.2:1`) | `#dab156` (`yellow-800`, AA `8.8:1`) |
| `--seed-critical` | 차단(401/422/429)·오류·위험 전경/아이콘 | `#ca1d13` (`red-800`, AA `5.9:1`) | `#ff6e60` (`red-700`, AA `6.1:1`) |
| `--seed-critical-weak` | 인라인 위험 배너·X-Ray 하이라이트 약한 바탕 | `#fdf0f0` (`red-100`) | `#322323` (`red-100`) |

> **상태 표현 원칙**: 정상·주의·정보 배지는 별도 파스텔 배경/테두리 색을 늘리지 않고 공통 표면(`--seed-bg-subtle`) + 공통 경계(`--seed-stroke-neutral`) 위에 **점/아이콘 색상과 명확한 상태 텍스트(`정상` · `주의` · `위험`)**로 표현한다.

### 1.2 Typography Scale (7 Exact SEED Static Sizes)
| Token | Size / Line-Height | 지정 용도 |
|---|---|---|
| `--seed-font-t1` | `11px` / `15px` | 코드 배지, 단축키, 세부 기술 메타 태그 |
| `--seed-font-t2` | `12px` / `16px` | 보조 캡션, 상태 알약(Pill), 테이블 헤더 |
| `--seed-font-t3` | `13px` / `18px` | 테이블 셀, 보조 버튼, 필터/샘플 칩 |
| `--seed-font-t4` | `14px` / `20px` | 기본 본문, 폼 입력창(`input`/`select`/`textarea`), 주요 실행 버튼 |
| `--seed-font-t5` | `16px` / `24px` | 패널·카드 제목, 상단 서비스 타이틀 |
| `--seed-font-t7` | `20px` / `27px` | 워크스페이스 섹션 헤더, 보조 지표 수치 |
| `--seed-font-t9` | `24px` / `32px` | 핵심 KPI 대표 수치 |

### 1.3 Radius & Spacing Scale (4 Exact Radii · 4px Base Grid)
- **Radius**: `--seed-radius-r1: 4px` (인라인 코드·30셀 매트릭스) · `--seed-radius-r2: 8px` (입력창·버튼·내부 박스) · `--seed-radius-r3: 12px` (패널·카드) · `--seed-radius-full: 9999px` (상태 배지·세그먼트 탭).
- **Spacing**: `--seed-space-1: 4px`, `--seed-space-2: 8px`, `--seed-space-3: 12px`, `--seed-space-4: 16px`, `--seed-space-5: 20px`, `--seed-space-6: 24px`.

---

## 2. 부품 (Component & State Completeness)
모든 상호작용 부품은 아래 상태를 빠짐없이 정의한다.
- **Segmented Workspace Tabs (`role="tablist"`)**: `[AI 요청]` · `[운영 분석]` — `aria-selected`, 키보드 좌/우 화살표 전환, 선택 탭 강조.
- **Action Button**: `default`, `:hover`, `:active` (`scale(0.98)` 피드백), `:focus-visible` (`2px solid var(--seed-brand-solid)`), `:disabled` / `[data-busy="true"]` (중복 클릭 방지 + 진행 문구).
- **Form Field (`select`, `input`, `textarea`)**: 라벨 연결, `:focus-visible`, **필드별 인라인 오류 메시지(`role="alert"`, 입력값 유지)**, 보안 X-Ray 실시간 감지 상태.
- **Async Panel (`Briefing`, `Second Brain`, `Workflow Recommender`, `Feed`)**: `loading` (명시적 로딩 상태), `empty` (`위험 신호 없음` vs `표본 수집 전` vs `검색 결과 없음` 구분), `error` (`조회 실패` 및 재시도 버튼).

---

## 3. 금지 (Concrete Anti-Slop Prohibitions)
1. **크림색·베이지 배경 금지**: `#f6f6f4`, `#fafaf8`, `#fdfcf7`, `#f9f7f5` 등 따뜻한 크림 배경 사용 금지.
2. **토큰 외 색상·반픽셀 크기 금지**: `:root` 블록 밖에서 `#hex`, `rgb()`, `rgba()`, `hsl()` 직접 작성 금지; `10.5px`, `11.5px`, `12.5px`, `13.5px`, `15.5px` 등 반픽셀 글자 크기 및 `5px`, `9px` 어중간한 반경 금지.
3. **기울임체·영문 대문자 슬로건 금지**: 제목 `font-style: italic` 강조 금지, 제목 위 자간 벌린 영문 장식 문구(`AI POWERED NEXT-GEN...`) 금지.
4. **지어낸 숫자·가짜 후기·과장 판정 금지**: 실측 근거 없는 사용자 수·별점·전환율 표기 금지. 표본이 없을 때는 `실측 표본 수집 전`으로, 일반 `401`은 `인증 거부 (401)`로, 비-PII `422`는 `요청 키 본문 충돌`로 정확히 표기.
5. **인라인 `style` 및 외부 CDN 절대 금지**: `style="..."` 속성 0건, 외부 폰트/스크립트/이미지 URL 0건 유지(`default-src 'none'`).

---

## 4. 문구 (Operational Copywriting Rules)
- 추상적 홍보 문구(*"안전하고 알뜰한 우리 회사 AI"*) 대신 **대상·수치·산정 기준**을 적는다(예: *"5단계 요청 파이프라인 · 인증 → PII 차단 → 부서 격리 캐시 → 행 잠금 예산 예약 → 자동 폴백"*).
- 모든 실행 버튼은 클릭 결과를 예고한다: `프롬프트 전송`, `예약 해제 승인 요청`, `근거 문서 열기`, `템플릿 입력창에 적용`.

---

## 5. 시각 자산 및 외부 오픈소스 재료 (Verified Visual Assets Only)
- **디자인 토큰 기반**: 당근 **SEED Design System v3** (`@seed-design/css`, `Apache-2.0`, `https://github.com/daangn/seed-design`, 2026-12 확인) — 정적 12색·7타이포·4반경 서브셋 이식 및 코발트 브랜드(`#135fcd`/`#41a2f9`) 오버라이드.
- **아이콘 세트**: **Lucide Icons** (`v0.469.0`, `ISC`, `https://github.com/lucide-icons/lucide`, 2026-12 확인) — 외부 CDN 요청 없이 일관된 `stroke-width: 1.85~2.0` 인라인 정적 SVG로만 사용하며 유니코드 특수문자·이모지 대용을 금지한다.
- **차트 및 구조도 (v8 데이터 관측 대시보드 7종 인라인 데이터 시각화)**: 균등 스탯 카드 나열을 배제하고 비대칭 12컬럼 대시보드 밴드(`8:4`, `5:7`, `5:4:3`, `6:6`) 위에 ① 실시간 요청 지연 시계열(24버킷 결과 막대 + 3점 이동평균 영역/추세선 + `500ms` SLO 임계선), ② 5단계 검문소 처리량 퍼널 바, ③ `270°` 방사형 캐시 적중 게이지(`5.10%` 5-VM 손익분기 마커), ④ 비용 귀속 워터폴 차트(`기준 원가 → -절감 귀속 → =확정 지출`), ⑤ 컬럼 정렬 가능한 부서 원장 데이터 테이블 + 인라인 불릿 게이지(`80%` Soft-Cap 점선), ⑥ CPG `SELECT` 전용 정량 예측 시계열·신뢰구간 팬 차트 및 SHAP 피처 기여도 누적 바(`ADR-007`), ⑦ `2×2` 통제 요인 분리 비교 막대 및 S4 PII 차단 파레토 차트를 외부 차트 라이브러리 없이 순수 인라인 SVG(`role="img"`, `aria-label`)로 구현한다. 모든 `docs/diagrams/*.svg` 구조도는 흰 바탕(`#ffffff`)과 시맨틱 토큰을 사용하며 카드 좌측 두꺼운 색 테두리(`border-left > 1px`)를 금지한다.

---

## 6. 마지막 확인 (SEED Doctor Static Test + Playwright DOM & Screenshot Gate)
1. **정적 계약 테스트 (`pytest`)**: `:root` 외부 색상 리터럴 `0건`, 비허용 `font-size` `0건`, 비허용 `border-radius` `0건`, 인라인 `style` `0건`, **라이트·다크 양쪽 테마의 6개 전경 토큰×`layer`/`subtle` 표면 조합 및 3개 솔리드 버튼 전경 조합(테마당 15개 사용 색상 쌍) WCAG 2.1 AA(`>= 4.5:1`) 수학적 자동 검증(`test_seed_doctor_static_css_wcag_contrast_and_byte_exact_csp`)**, Strict Hash CSP 일치 자동 검증.
2. **실브라우저 DOM 계수 & 캡처 육안 검수 (`Playwright`)**: 동일 `1440×960` 뷰포트에서 실제 렌더링된 고유 색상 `<= 12개`, 고유 글자 크기 `<= 7종`, 고유 반경 `<= 4종`, CSP/콘솔 오류 `0건`을 라이트·다크 양쪽 탭에서 측정하고 캡처를 육안 확인한다.

## 대시보드에 적용한 설계 기준

직원은 부서를 고르고 질문을 보냅니다. 요청과 결과를 나란히 두고, 작은 화면에서는 질문 아래로 결과를 이어서 보여 줍니다. 운영자는 부서별 예산과 경보를 먼저 확인하고 필요한 경우에만 상세 기록을 엽니다. 글꼴은 기기에 설치된 Pretendard, Noto Sans KR, 운영체제 한글 글꼴 순으로 사용합니다.

- [Cloudflare AI Gateway](https://developers.cloudflare.com/ai-gateway/observability/analytics/)와 [Langfuse](https://langfuse.com/docs/metrics/overview)를 참고해 요청의 비용, 지연과 재사용 여부를 함께 표시했습니다.
- [Vercel AI Gateway](https://vercel.com/changelog/ai-gateway-logs)의 요청 단위 조회를 참고해 처리 결과를 먼저 보여주고 원본 응답은 접었습니다.
- [Grafana](https://grafana.com/docs/grafana/latest/visualizations/dashboards/build-dashboards/best-practices/)의 요약에서 상세로 이동하는 구성을 참고했습니다. 실시간 원장과 과거 클라우드 실험은 구획을 나눴습니다.
- [SEED Design](https://seed-design.io/)의 크기와 상태 표현 원칙을 반영했습니다. 응답 시간 막대는 같은 질문의 첫 호출과 재사용이 모두 확인된 경우에만 표시합니다.

### 같은 질문의 두 결과를 읽는 순서

[우디디자인랩](https://woodydesignlab.com/ui/full)의 『헷갈리는 UI 이름 사전』과 『디자이너 없이 만드는 UX/UI』를 참고했습니다. 처음 들어온 직원이 한 번에 비교할 수 있도록 다음과 같이 정리했습니다.

- 첫 화면에서 **같은 질문 두 번 보내기**를 강조합니다. 필터 때문에 보이는 기록이 없을 때는 전체 기록을 다시 볼 수 있게 합니다.
- 답변을 다시 사용했는지 먼저 알려 줍니다. 첫 요청과 재사용의 응답 시간과 모의 비용은 같은 열에 맞추고, 막대 옆에 수치도 적습니다.
- 첫 요청의 상세 정보와 원본 응답은 필요할 때 펼칩니다. 보고서 첫 장에는 결과 부분을 크게 싣고 전체 화면은 그림 아래에서 연결합니다.

### 요청 경로와 동작 줄이기

- 서버 응답을 받으면 모든 단계의 결과를 한 번에 확정합니다. 밑줄은 거친 단계만 순서대로 강조하며, 시간 측정에는 쓰지 않습니다. 실제 응답 시간은 결과 카드에 밀리초로 표시합니다.
- **경로 다시 보기**는 이미 표시한 경로를 강조합니다. 누적 건수나 예산은 바뀌지 않습니다. 다음 결과가 도착하면 이전 강조는 즉시 취소합니다.
- 결과 카드는 210ms 동안 나타납니다. 시간 비교 막대는 360ms 동안 같은 비율로 펼칩니다. 경로는 단계별로 106ms 간격을 두고 밑줄을 190ms 동안 그립니다.
- 기기의 동작 줄이기를 켜는 즉시 강조를 멈추고 다시 보기 버튼을 숨깁니다. 980px 이하에서는 처리 단계를 세로로 배치합니다.
