"""Step 2 — PII regex + Luhn + NFKC guardrail (runs BEFORE cache and on completions).

Only synthetic patterns are ever used in tests/docs. Detection runs on both raw
text and an NFKC-normalised copy with zero-width characters removed so that
full-width digits (U+FF10..FF19) or invisible separators cannot bypass it.

Red-team hardened:
- Credit cards require Luhn checksum validation and exclude decimal fractions
  (e.g. `0.4829103847561928` from `Math.random()` never triggers a false 422).
- Korean RRN catches both hyphenated (`900101-1234567`) and hyphen-less 13-digit
  forms (`9001011234567`) validated against calendar month/day bounds (01-12, 01-31).
- Korean mobile phone catches dash, space, dot, and contiguous separators.
- Output completion scanning (`redact_pii`) ensures no upstream completion leaks PII.

The matched value is NEVER returned, logged or stored — only the PII *type*.
"""

from __future__ import annotations

import re
import unicodedata

_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_UNICODE_DASHES = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d]")

# 16-digit PAN (allows mixed dash/space separators, excludes decimals) + 15-digit Amex (34xx/37xx)
_CARD_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<![\d.])\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}(?!\d)"),
    re.compile(r"(?<![\d.])3[47]\d{2}[- ]?\d{6}[- ]?\d{5}(?!\d)"),
)

# Order matters only for reporting (most specific first).
PII_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    # Korean resident registration number: hyphenated OR contiguous valid-date 13-digit
    "rrn": (
        re.compile(r"(?<!\d)\d{6}\s?-\s?[1-4]\d{6}(?!\d)"),
        re.compile(r"(?<![\d.])\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])[1-4]\d{6}(?!\d)"),
    ),
    # 15/16-digit card number (Luhn-checked in _has_valid_card; decimal fractions excluded)
    "card": _CARD_PATTERNS,
    # Korean mobile phone number (domestic 01x or +82 international; dash/space/dot/mixed/contiguous)
    "phone": (re.compile(r"(?<![\d.])(?:\+?82[\s.-]?0?|0)1[016789][\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)"),),
    "email": (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),),
    # Secret-looking API keys: OpenAI-style, AWS access key id, and ModelPort's own keys
    "api_key": (
        re.compile(r"sk-[A-Za-z0-9]{16,}"),
        re.compile(r"(?<![0-9A-Z])AKIA[0-9A-Z]{16}(?![0-9A-Z])"),
        re.compile(r"mp_(?:demo|live)_[a-z]{2,8}_[A-Za-z0-9_-]{8,}"),
    ),
}

PII_TYPES = tuple(PII_PATTERNS)


def luhn_valid(digits: str) -> bool:
    """Return True if a digit-only string passes the Luhn mod-10 checksum."""
    if not digits.isdigit() or len(digits) < 13:
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        d = ord(ch) - 48
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (total % 10) == 0


def normalize_for_scan(text: str) -> str:
    return _UNICODE_DASHES.sub("-", _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", text)))


def _has_valid_card(text: str) -> bool:
    for pat in _CARD_PATTERNS:
        for m in pat.finditer(text):
            digits = re.sub(r"[^0-9]", "", m.group(0))
            if luhn_valid(digits):
                return True
    return False


def detect_pii(text: str) -> list[str]:
    """Return the list of PII types found (empty list = clean)."""
    candidates = (text, normalize_for_scan(text))
    found: list[str] = []
    for pii_type, patterns in PII_PATTERNS.items():
        if pii_type == "card":
            if any(_has_valid_card(c) for c in candidates):
                found.append(pii_type)
        elif any(p.search(c) for p in patterns for c in candidates):
            found.append(pii_type)
    return found


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Scan an upstream completion and redact any detected PII before returning/caching."""
    found = detect_pii(text)
    if not found:
        return text, []
    redacted = normalize_for_scan(text)
    for pii_type, patterns in PII_PATTERNS.items():
        if pii_type not in found:
            continue
        if pii_type == "card":
            for pat in _CARD_PATTERNS:
                redacted = pat.sub(
                    lambda m: "[REDACTED:CARD]" if luhn_valid(re.sub(r"[^0-9]", "", m.group(0))) else m.group(0),
                    redacted,
                )
        else:
            tag = f"[REDACTED:{pii_type.upper()}]"
            for pat in patterns:
                redacted = pat.sub(tag, redacted)
    return redacted, found
