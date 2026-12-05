from datetime import UTC, datetime
from types import SimpleNamespace

from distributary.core.schemas import SolverOut


def test_solver_out_reads_standard() -> None:
    now = datetime.now(UTC)
    row = SimpleNamespace(
        id=1,
        language="python",
        code="",
        problem_id=2,
        compiled=False,
        stdout="",
        stderr="",
        created_at=now,
        updated_at=now,
        standard=True,
        expected="AC",
    )
    out = SolverOut.model_validate(row)
    assert out.standard is True
