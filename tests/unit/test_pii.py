"""PII guardrail unit tests (synthetic values only)."""

from __future__ import annotations

import pytest

from app.gateway.pii import detect_pii

_SK = "sk-" + "Ab1" * 6
_AKIA = "AKIA" + "IOSFODNN7EXAMPLE"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("주민번호 900101-1234567", "rrn"),
        ("주민번호 900101 - 2234567", "rrn"),
        ("call 01012345678", "phone"),
        ("call 011-123-4567", "phone"),
        ("mail a.b+c@example.co.kr", "email"),
        ("card 4111 1111 1111 1111", "card"),
        ("card 4111111111111111", "card"),
        (f"key={_SK}", "api_key"),
        (f"id {_AKIA}", "api_key"),
        ("leaked mp_demo_mkt_0000000001 key", "api_key"),
        ("zero\u200bwidth 010\u200b-1234-5678", "phone"),
        ("전각 ０１０-１２３４-５６７８", "phone"),
    ],
)
def test_detects_synthetic_pii(text, expected):
    assert expected in detect_pii(text)


@pytest.mark.parametrize(
    "text",
    [
        "2026-12-14 마감 일정 정리",
        "주문번호 1234-5678 처리 현황",
        "매출 12,345,678원 분석",
        "sk-short 은 키가 아님",
        "버전 v1.2.3 릴리스 노트",
        "IP 10.0.12.34 서버 점검",
    ],
)
def test_clean_prompts_pass(text):
    assert detect_pii(text) == []
