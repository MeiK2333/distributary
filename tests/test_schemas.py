from datetime import UTC, datetime
from types import SimpleNamespace

from distributary.core.schemas import SOLVER_EXPECTED_VALUES, SolverOut
from distributary.core.verdict import Verdict


def test_solver_expected_values() -> None:
    assert SOLVER_EXPECTED_VALUES == {
        "ACCEPTED",
        "WRONG_ANSWER",
        "RUNTIME_ERROR",
        "TIME_LIMIT_EXCEEDED",
        "MEMORY_LIMIT_EXCEEDED",
        "OUTPUT_LIMIT_EXCEEDED",
    }


def test_solver_out_last_run_defaults_to_none() -> None:
    now = datetime.now(UTC)
    row = SimpleNamespace(
        id=1,
        language="python",
        code="",
        problem_id=2,
        created_at=now,
        updated_at=now,
        standard=True,
        expected="ACCEPTED",
    )
    out = SolverOut.model_validate(row)
    assert out.expected is Verdict.ACCEPTED
    assert out.last_run is None
