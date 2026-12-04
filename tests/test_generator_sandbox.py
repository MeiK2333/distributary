import shutil
from pathlib import Path

import pytest
from river import River

from distributary.core.languages import LANGUAGES
from distributary.worker.generator import limits_for
from distributary.worker.runner import BuildFailure, Program, build, run

# scripts/seed/A/generator.cpp 同款：testlib generator，种子取自整条命令行
TESTLIB_GEN = (
    "#include <testlib.h>\n"
    "int main(int argc, char* argv[]) {\n"
    "    registerGen(argc, argv, 1);\n"
    '    std::cout << rnd.next(0LL, 1000000000LL) << "\\n";\n'
    "}\n"
)


@pytest.mark.sandbox
def test_testlib_generator_is_deterministic(rootfs_dir: Path) -> None:
    path = rootfs_dir / "cpp"
    if not path.is_dir():
        pytest.skip(f"rootfs 未构建：{path}")
    river = River(rootfs=path)
    outcome = build(river, LANGUAGES["cpp"], TESTLIB_GEN)
    assert not isinstance(outcome, BuildFailure), outcome
    assert isinstance(outcome, Program)
    try:
        first = run(river, outcome, None, limits=limits_for(), args=["1"])
        again = run(river, outcome, None, limits=limits_for(), args=["1"])
        other = run(river, outcome, None, limits=limits_for(), args=["2"])
    finally:
        shutil.rmtree(outcome.dir, ignore_errors=True)

    assert first.status == "AC", first.error
    assert first.stdout == again.stdout
    assert first.stdout != other.stdout
