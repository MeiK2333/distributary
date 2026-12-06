from pathlib import Path

import pytest
from river import RiverError

from distributary.core.languages import LANGUAGES
from distributary.core.verdict import Verdict
from distributary.worker import buildcheck
from distributary.worker.runner import BuildFailure, Program


class _Boom(RiverError):
    pass


def _fake_build(monkeypatch: pytest.MonkeyPatch, outcome: object) -> list[object]:
    """把 buildcheck 里的 get_river / get_or_build / release 换成假实现。

    outcome 是 get_or_build 的返回值或要抛的异常；返回记录 release 调用的列表。
    """
    monkeypatch.setattr(buildcheck, "get_river", lambda key: object())
    released: list[object] = []

    def fake_get_or_build(river, language, code):
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def fake_release(program):
        released.append(program)

    monkeypatch.setattr(buildcheck, "get_or_build", fake_get_or_build)
    monkeypatch.setattr(buildcheck, "release", fake_release)
    return released


def test_unknown_language_is_error() -> None:
    out = buildcheck.check("rust", "fn main() {}")

    assert out["status"] == "error"
    assert "rust" in out["error"]


def test_build_ok_releases_program(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    directory = tmp_path / "build"
    directory.mkdir()
    (directory / "main").write_bytes(b"")
    program = Program(language=LANGUAGES["cpp"], dir=directory, files={})
    released = _fake_build(monkeypatch, program)

    out = buildcheck.check("cpp", "int main(){}")

    assert out == {
        "status": "ok",
        "log": "",
        "error": "",
        "time_ms": 0,
        "memory_bytes": 0,
    }
    # 编译检查是「预热」：产物归还缓存，不再当场删除
    assert released == [program]
    assert directory.exists()


def test_build_failure_returns_log(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_build(
        monkeypatch,
        BuildFailure(
            status=Verdict.COMPILE_ERROR, log="boom", cpu_time_ms=12, memory_bytes=34
        ),
    )

    out = buildcheck.check("cpp", "int main(){")

    assert out == {
        "status": "failed",
        "log": "boom",
        "error": "",
        "time_ms": 12,
        "memory_bytes": 34,
    }


def test_missing_rootfs_is_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(key: str) -> None:
        raise FileNotFoundError(f"rootfs 不存在: {key}")

    monkeypatch.setattr(buildcheck, "get_river", missing)

    out = buildcheck.check("cpp", "int main(){}")

    assert out["status"] == "error"
    assert "FileNotFoundError" in out["error"]


def test_river_error_is_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_build(monkeypatch, _Boom("cgroup not delegated"))

    out = buildcheck.check("cpp", "int main(){}")

    assert out["status"] == "error"
    assert "cgroup not delegated" in out["error"]


def test_unexpected_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    """真 bug 不伪装成环境问题：照常抛出，任务记 FAILURE。"""
    _fake_build(monkeypatch, RuntimeError("bug"))

    with pytest.raises(RuntimeError):
        buildcheck.check("cpp", "int main(){}")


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

# scripts/seed/A/generator.cpp 同款：testlib 版代码靠 rootfs 里的 /usr/include/testlib.h
TESTLIB_GEN = (
    "#include <testlib.h>\n"
    "int main(int argc, char* argv[]) {\n"
    "    registerGen(argc, argv, 1);\n"
    '    std::cout << rnd.next(0LL, 1000000000LL) << "\\n";\n'
    "}\n"
)


def _need_rootfs(rootfs_dir: Path, lang: str) -> None:
    if not (rootfs_dir / lang).is_dir():
        pytest.skip(f"rootfs 未构建：{rootfs_dir / lang}")


@pytest.mark.sandbox
@pytest.mark.parametrize("lang", sorted(A_PLUS_B))
def test_check_accepts_buildable_code(rootfs_dir: Path, lang: str) -> None:
    _need_rootfs(rootfs_dir, lang)

    assert buildcheck.check(lang, A_PLUS_B[lang])["status"] == "ok"


@pytest.mark.sandbox
@pytest.mark.parametrize("lang", sorted(BROKEN))
def test_check_rejects_broken_code(rootfs_dir: Path, lang: str) -> None:
    _need_rootfs(rootfs_dir, lang)

    out = buildcheck.check(lang, BROKEN[lang])

    assert out["status"] == "failed"
    assert out["log"].strip()


@pytest.mark.sandbox
def test_check_accepts_testlib_code(rootfs_dir: Path) -> None:
    _need_rootfs(rootfs_dir, "cpp")

    assert buildcheck.check("cpp", TESTLIB_GEN)["status"] == "ok"
