"""Synthetic demo seed data (NOT real keys, NOT real departments).

The plaintext demo keys below are intentionally low-entropy dummy strings
(`mp_demo_<dept>_0000000001`) so that they are obviously fake. Only their
SHA-256 hashes are stored in the database. Rotate them with
`POST /admin/keys/{dept_id}/rotate` right after deploying a public demo.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal

# (dept_id, display_name, monthly_budget_usd)
DEMO_DEPARTMENTS: list[tuple[str, str, Decimal]] = [
    ("mkt", "Marketing (synthetic)", Decimal("50.00")),
    ("dev", "R&D (synthetic)", Decimal("100.00")),
    ("fin", "Finance (synthetic)", Decimal("30.00")),
    # Deliberately tiny budget so the 429 budget scenario is easy to demo.
    ("hr", "HR (synthetic, tight demo budget)", Decimal("0.01")),
]


def demo_key(dept_id: str) -> str:
    """Synthetic demo API key for a department (dummy, documented, rotatable)."""
    return f"mp_demo_{dept_id}_0000000001"


def hash_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def key_prefix(api_key: str) -> str:
    """Non-secret display prefix, e.g. 'mp_demo_mkt_'."""
    parts = api_key.split("_")
    return "_".join(parts[:3]) + "_" if len(parts) >= 4 else api_key[:8]
