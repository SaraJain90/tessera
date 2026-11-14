import json

import pytest
from mcp_types import CallToolResult, TextContent

from tessera.dev.notion_access import Access, fetch_access, p50_p95


def _result(text: str, is_error: bool) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=is_error)


def test_successful_fetch_opens_the_page() -> None:
    assert fetch_access(_result('{"title": "Volunteer roster"}', is_error=False)) is Access.OPEN


def test_not_found_is_a_denial() -> None:
    error = json.dumps({"name": "APIResponseError", "code": "object_not_found"})
    assert fetch_access(_result(error, is_error=True)) is Access.DENIED


def test_rate_limit_grants_nothing() -> None:
    error = json.dumps({"code": "rate_limited", "retry_after_seconds": 2})
    assert fetch_access(_result(error, is_error=True)) is Access.ERROR


def test_unreadable_error_grants_nothing() -> None:
    assert fetch_access(_result("upstream timeout", is_error=True)) is Access.ERROR


def test_p50_and_p95_of_fetch_times() -> None:
    p50, p95 = p50_p95([i / 100 for i in range(1, 101)])
    assert p50 == pytest.approx(0.505)
    assert p95 == pytest.approx(0.9505)
