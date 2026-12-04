import shutil
from pathlib import Path

import pytest
from river import River

from distributary.core.languages import LANGUAGES
from distributary.core.verdict import Verdict
from distributary.worker.runner import BuildFailure, Limits, Program, build, run

A_PLUS_B = {
    "python": "a, b = map(int, input().split())\nprint(a + b)\n",
    "cpp": '#include <cstdio>\nint main(){int a,b;scanf("%d %d",&a,&b);printf("%d\\n",a+b);}\n',
    "java": (
        "import java.util.Scanner;\n"
        "public class Main{public static void main(String[] a){"
        "Scanner s=new Scanner(System.in);"
        "System.out.println(s.nextInt()+s.nextInt());}}\n"
    ),
}

BROKEN = {
    "python": "def f(:\n",
    "cpp": "int main(){ return x; }\n",
    "java": "public class Main { int x = ; }\n",
}

_LIMITS = Limits(
    wall_time_ms=10_000,
    memory_bytes=256 << 20,
    cpu_time_ms=2000,
    stack_bytes=256 << 20,
)


def _river(rootfs_dir: Path, lang: str) -> River:
    path = rootfs_dir / lang
    if not path.is_dir():
        pytest.skip(f"rootfs 未构建：{path}")
    return River(rootfs=path)


def _build_and_run(
    river: River,
    lang: str,
    code: str,
    stdin: str,
    tmp_path: Path,
    *,
    limits: Limits = _LIMITS,
):
    outcome = build(river, LANGUAGES[lang], code)
    if isinstance(outcome, BuildFailure):
        return outcome, None
    try:
        input_path = tmp_path / "1.in"
        input_path.write_text(stdin, encoding="utf-8")
        return outcome, run(river, outcome, input_path, limits=limits)
    finally:
        shutil.rmtree(outcome.dir, ignore_errors=True)


@pytest.mark.sandbox
@pytest.mark.parametrize("lang", sorted(A_PLUS_B))
def test_build_and_run(rootfs_dir: Path, lang: str, tmp_path: Path) -> None:
    river = _river(rootfs_dir, lang)
    program, result = _build_and_run(river, lang, A_PLUS_B[lang], "1 2\n", tmp_path)
    assert not isinstance(program, BuildFailure), program
    assert isinstance(program, Program)
    assert result is not None
    assert result.status == "AC", result.error
    assert result.stdout == b"3\n"


@pytest.mark.sandbox
def test_compiled_artifact_keeps_exec_bit(rootfs_dir: Path, tmp_path: Path) -> None:
    river = _river(rootfs_dir, "cpp")
    program = build(river, LANGUAGES["cpp"], A_PLUS_B["cpp"])
    assert isinstance(program, Program)
    try:
        assert program.files["main"].stat().st_mode & 0o111
    finally:
        shutil.rmtree(program.dir, ignore_errors=True)


@pytest.mark.sandbox
@pytest.mark.parametrize("lang", sorted(BROKEN))
def test_build_failure(rootfs_dir: Path, lang: str, tmp_path: Path) -> None:
    river = _river(rootfs_dir, lang)
    outcome, result = _build_and_run(river, lang, BROKEN[lang], "", tmp_path)
    assert isinstance(outcome, BuildFailure)
    assert outcome.status is Verdict.COMPILE_ERROR
    assert outcome.log.strip()
    assert result is None


@pytest.mark.sandbox
def test_cpu_limit_is_enforced(rootfs_dir: Path, tmp_path: Path) -> None:
    river = _river(rootfs_dir, "python")
    limits = Limits(
        wall_time_ms=10_000,
        memory_bytes=256 << 20,
        cpu_time_ms=1000,
        stack_bytes=256 << 20,
    )
    _, result = _build_and_run(
        river, "python", "while True:\n    pass\n", "", tmp_path, limits=limits
    )
    assert result is not None
    assert result.status == "TLE"


@pytest.mark.sandbox
def test_python_big_int_is_not_limited(rootfs_dir: Path, tmp_path: Path) -> None:
    river = _river(rootfs_dir, "python")
    _, result = _build_and_run(
        river, "python", "print(len(str(10**10000)))\n", "", tmp_path
    )
    assert result is not None
    assert result.status == "AC", result.error
    assert result.stdout == b"10001\n"
