# AGENTS.md — ModelPort Lite Multi-AI & SEED Design Governance

Follow `SPEC.md`, `CLAUDE.md`, `docs/DESIGN_SYSTEM.md`, and `.claude/settings.json` strictly.

## 1. Security & Infrastructure Invariants
- Never read, print, or commit `terraform.tfvars`, `*.tfstate*`, `.env*`, or private keys.
- Respect 1-File-1-AI ownership boundaries defined in `SPEC.md` Section 5.
- All data and keys in this repository MUST be 100% synthetic; never store raw prompts in DB, Redis, Second Brain notes, or logs.

## 2. 6-Part Anti-Slop UI Rules (Karrot SEED v3 Token Adaptation)
1. **값 (Tokens)**: In `app/gateway/static/console.html`, use ONLY the 12 semantic `--seed-*` color tokens per theme (ModelPort Cobalt brand override `#135fcd` light / `#41a2f9` dark), 7 static font sizes (`11/12/13/14/16/20/24px`), and 4 radii (`4/8/12/9999px`).
2. **부품 (Components & States)**: Every button, input, tab, and async panel must implement `default`, `hover`, `active`, `focus-visible`, `disabled/busy`, `empty`, and field-linked inline `error` states.
3. **금지 (Prohibitions)**:
   - NO warm cream backgrounds (`#f6f6f4`, `#fafaf8` banned).
   - NO raw `#hex`, `rgb()`, or `rgba()` literals outside `:root` token blocks; NO half-pixel font sizes (`11.5px`, `13.5px`, `15.5px` banned).
   - NO italic headline emphasis, NO tracked-out English marketing eyebrows, NO fabricated metrics/reviews.
   - NO external CDNs and NO inline `style=""` attributes (Strict Hash CSP `default-src 'none'`).
4. **문구 (Copy)**: Write factual Korean operational labels (`대상 · 수치 · 산정 기준`); buttons must state exact outcome (`템플릿 입력창에 적용`, `예약 해제 승인 요청`). Distinguish `위험 신호 없음`, `실측 표본 수집 전`, and `조회 실패`.
5. **시각 자산 (Visuals)**: Use verified inline SVG icons/charts wired to `var(--seed-*)` tokens only; zero external image URLs.
6. **마지막 확인 (Verification)**: Run `pytest -q` (static SEED Doctor token lint + unit suite) AND Playwright browser audit confirming `<= 12` rendered colors, `<= 7` rendered font sizes, `0` CSP/page errors, and inspect Light/Dark screenshots visually before finishing.
