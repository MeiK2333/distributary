import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from river import CopyOutError, ExecResult, River

from distributary.core.languages import Language
from distributary.core.verdict import Verdict
from distributary.worker.sandbox import verdict_of

# 构建阶段：stderr 上限 1 MiB，产物 64 MiB，编译器日志入库前截断到 64 KiB
_BUILD_STDERR_BYTES = 1 << 20
_BUILD_ARTIFACT_BYTES = 64 << 20
_BUILD_LOG_CHARS = 64 << 10
_INPUT_NAME = "input.txt"


@dataclass(frozen=True)
class Limits:
    wall_time_ms: int
    memory_bytes: int
    cpu_time_ms: int | None = None  # 求解器运行 = time_limit
    stack_bytes: int | None = None  # 求解器运行 = memory_bytes
    stdout_bytes: int = 64 << 20
    stderr_bytes: int = 8 << 20  # 超限同样 OLE；入库只留前 8 KiB
    proc_limit: int = 64


@dataclass
class Program:
    language: Language
    dir: Path  # 宿主临时目录，run 结束后由调用方删除
    # 运行阶段拷入沙盒的文件：源码（解释型）或产物（编译型），都是宿主路径
    files: dict[str, Path]


@dataclass(frozen=True)
class BuildFailure:
    status: Verdict  # 固定为 COMPILE_ERROR
    log: str  # 编译器 stderr，截断到 64 KiB
    cpu_time_ms: int
    memory_bytes: int


def _decode(data: bytes | None) -> str:
    return data.decode("utf-8", errors="replace") if data else ""


# 各执行阶段的诊断输出落库（tests 表 StageOutputMixin 字段）前的截断上限
OUTPUT_KEEP_BYTES = 8 << 10


def keep_output(data: bytes | None) -> str:
    """阶段输出截断：只保留前 8 KiB 转 UTF-8 存库，None / 空输出一律空串。"""
    return (data or b"")[:OUTPUT_KEEP_BYTES].decode("utf-8", errors="replace")


def run_command(language: Language, limits: Limits) -> tuple[str, ...]:
    """把 {mem_mb} / {stack_mb} 填进运行命令。

    两者都从内存限额（MiB）推出：栈与内存限额一致；JVM 读不到 cgroup 限额，
    堆要留出 JVM 自身开销，否则堆满时会被 OOM-kill。
    """
    limit_mb = limits.memory_bytes >> 20
    heap_mb = max(limit_mb * 3 // 4 - 32, 32)
    return tuple(
        part.format(mem_mb=heap_mb, stack_mb=limit_mb) for part in language.run
    )


def judge(result: ExecResult, language: Language) -> Verdict:
    """ExecResult -> Verdict。AC（exit 0）记 ACCEPTED；Java 的 OOME 映射为 MLE。"""
    verdict = verdict_of(result)
    if verdict is None:
        return Verdict.ACCEPTED
    if (
        verdict is Verdict.RUNTIME_ERROR
        and language.key == "java"
        and b"java.lang.OutOfMemoryError" in (result.stderr or b"")
    ):
        return Verdict.MEMORY_LIMIT_EXCEEDED
    return verdict


def build(river: River, language: Language, code: str) -> Program | BuildFailure:
    """在沙盒内构建。产物 copy_out 到宿主临时目录，river >= 0.1.3 保留执行位。

    构建失败（RE）时 river 抛 CopyOutError，其 .result 是已结束运行的判定，
    与正常返回的 ExecResult 走同一分支。
    """
    directory = Path(tempfile.mkdtemp(prefix="distributary-build-"))
    try:
        # 解释型语言运行阶段按宿主路径 copy_in 源码
        (directory / language.source).write_text(code, encoding="utf-8")
        if language.build is None:
            return _program(language, directory)

        try:
            result = river.exec(
                language.build[0],
                args=list(language.build[1:]),
                copy_in={language.source: code},
                copy_out={name: directory / name for name in language.artifacts},
                wall_time_limit_ms=language.build_wall_ms,
                memory_limit_bytes=language.build_memory_bytes,
                stderr_limit_bytes=_BUILD_STDERR_BYTES,
                copy_out_limit_bytes=_BUILD_ARTIFACT_BYTES,
                proc_limit=64,
            )
            missing = [
                name for name in language.artifacts if not (directory / name).is_file()
            ]
        except CopyOutError as err:
            result = err.result
            missing = list(language.artifacts)
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise

    if result.status != "AC" or missing:
        shutil.rmtree(directory, ignore_errors=True)
        log = _decode(result.stderr)[:_BUILD_LOG_CHARS]
        if result.status == "AC":
            log = f"构建成功但产物缺失：{', '.join(missing)}\n{log}"
        return BuildFailure(
            status=Verdict.COMPILE_ERROR,
            log=log,
            cpu_time_ms=result.cpu_time_used_ms,
            memory_bytes=result.memory_used_bytes,
        )
    return _program(language, directory)


def _program(language: Language, directory: Path) -> Program:
    names = language.artifacts or (language.source,)
    return Program(
        language=language,
        dir=directory,
        files={name: directory / name for name in names},
    )


def run(
    river: River,
    program: Program,
    input_path: Path | None,
    *,
    limits: Limits,
    args: Sequence[str] = (),
) -> ExecResult:
    """沙盒内运行一次。输入按宿主路径 copy_in（不计入解答的 cgroup 内存），走 stdin；
    input_path 为 None 时给空 stdin（Generator 不读输入）。"""
    command = run_command(program.language, limits)
    files = dict(program.files)
    stdin: dict[str, str | bytes] = {"stdin": b""}
    if input_path is not None:
        files[_INPUT_NAME] = input_path
        stdin = {"stdin_file": _INPUT_NAME}
    return river.exec(
        command[0],
        args=[*command[1:], *args],
        copy_in=files,
        **stdin,
        wall_time_limit_ms=limits.wall_time_ms,
        memory_limit_bytes=limits.memory_bytes,
        cpu_time_limit_ms=limits.cpu_time_ms,
        stack_limit_bytes=limits.stack_bytes,
        stdout_limit_bytes=limits.stdout_bytes,
        stderr_limit_bytes=limits.stderr_bytes,
        proc_limit=limits.proc_limit,
    )
