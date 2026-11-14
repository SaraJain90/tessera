import pytest

from tessera.dev.notion_access import p50_p95


def test_p50_and_p95_of_fetch_times() -> None:
    p50, p95 = p50_p95([i / 100 for i in range(1, 101)])
    assert p50 == pytest.approx(0.505)
    assert p95 == pytest.approx(0.9505)
