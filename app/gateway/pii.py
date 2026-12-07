"""Step 2 — PII regex guardrail (MUST run before the cache).

Only synthetic patterns are ever used in tests/docs. Detection runs on an
NFKC-normalised copy with zero-width characters removed so that full-width
digits (e.g. U+FF10..) or invisible separators cannot bypass the guardrail.

The matched value is NEVER returned, logged or stored — only the PII *type*.
"""

from __future__ import annotations

import re
import unicodedata

_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")

# Order matters only for reporting (most specific first).
PII_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    # Korean resident registration number (synthetic format check only)
    "rrn": (re.compile(r"(?<!\d)\d{6}\s?-\s?[1-4]\d{6}(?!\d)"),),
    # 16-digit card number (dash / space / contiguous)
    "card": (re.compile(r"(?<!\d)\d{4}([- ]?)\d{4}\1\d{4}\1\d{4}(?!\d)"),),
    # Korean mobile phone number
    "phone": (re.compile(r"(?<!\d)01[016789]-?\d{3,4}-?\d{4}(?!\d)"),),
    "email": (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),),
    # Secret-looking API keys: OpenAI-style, AWS access key id, and ModelPort's own keys
    "api_key": (
        re.compile(r"sk-[A-Za-z0-9]{16,}"),
        re.compile(r"(?<![0-9A-Z])AKIA[0-9A-Z]{16}(?![0-9A-Z])"),
        re.compile(r"mp_(?:demo|live)_[a-z]{2,8}_[A-Za-z0-9_-]{8,}"),
    ),
}

PII_TYPES = tuple(PII_PATTERNS)


def normalize_for_scan(text: str) -> str:
    return _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", text))


def detect_pii(text: str) -> list[str]:
    """Return the list of PII types found (empty list = clean)."""
    candidates = (text, normalize_for_scan(text))
    found: list[str] = []
    for pii_type, patterns in PII_PATTERNS.items():
        if any(p.search(c) for p in patterns for c in candidates):
            found.append(pii_type)
    return found
