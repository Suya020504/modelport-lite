"""ModelPort Lite AI Gateway (FastAPI).

Fixed 5-step pipeline (SPEC.md section 3):
  1) department API key auth (SHA-256)      -> 401
  2) PII regex guardrail (before cache!)    -> 422, raw prompt never stored
  3) Redis exact-match prompt cache         -> HIT = $0, Redis outage = bypass
  4) concurrency-safe budget reservation    -> 429, DB outage = fail-closed 503
  5) upstream mock model + single fallback  -> settle cost, audit, cache write
"""

__version__ = "1.0.0"
