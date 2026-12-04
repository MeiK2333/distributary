import pytest

from distributary.api.views.code_assets import stale_seconds


@pytest.mark.parametrize(
    ("state", "time_limit_ms", "seconds"),
    [
        # pending 固定 10 分钟，与时限无关
        ("pending", 1000, 600),
        ("pending", 600_000, 600),
        # running 取 max(10 分钟, 4 × time_limit + 2 分钟)
        ("running", 1000, 600),
        ("running", 120_000, 600),
        ("running", 150_000, 720),
        ("running", 600_000, 2520),
    ],
)
def test_stale_seconds(state: str, time_limit_ms: int, seconds: int) -> None:
    assert stale_seconds(state, time_limit_ms) == seconds
