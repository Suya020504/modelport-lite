# AGENTS.md — ModelPort Lite Multi-AI Governance

Follow `SPEC.md`, `CLAUDE.md`, and `.claude/settings.json` strictly.

- Never read, print, or commit `terraform.tfvars`, `*.tfstate*`, `.env*`, or private keys.
- Respect 1-File-1-AI ownership boundaries defined in `SPEC.md` Section 5.
- All data and keys in this repository MUST be 100% synthetic.
- Run local verification (`pytest -v` for app, `terraform fmt -check` + `validate` + `conftest` for IaC) before marking any milestone complete.
