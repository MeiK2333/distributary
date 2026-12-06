from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    key: str  # Solver.language，同时是 rootfs 目录名
    source: str  # 源文件在 /work 下的名字
    build: tuple[str, ...] | None  # 构建命令；None = 不构建
    artifacts: tuple[str, ...]  # 构建产物（/work 下路径），运行时 copy_in 回灌
    run: tuple[str, ...]  # 运行命令；元素可含 {mem_mb} / {stack_mb} 占位符，runner 填值
    build_wall_ms: int
    build_memory_bytes: int


LANGUAGES: dict[str, Language] = {
    lang.key: lang
    for lang in (
        Language(
            key="python",
            source="main.py",
            build=("python3", "-m", "py_compile", "main.py"),
            artifacts=(),
            run=("python3", "-X", "int_max_str_digits=0", "main.py"),
            build_wall_ms=60_000,
            build_memory_bytes=256 << 20,
        ),
        Language(
            key="cpp",
            source="main.cpp",
            build=(
                "g++",
                "-O2",
                "-std=gnu++20",
                "-pipe",
                "-Wall",
                "-o",
                "main",
                "main.cpp",
            ),
            artifacts=("main",),
            # river >= 0.1.3：产物按宿主路径 copy_in，保留执行位，直接执行；
            # 额外参数由 runner 通过 args 追加
            run=("./main",),
            build_wall_ms=60_000,
            build_memory_bytes=1 << 30,
        ),
        Language(
            key="java",
            source="Main.java",
            build=(
                "sh",
                "-c",
                (
                    "javac -encoding UTF-8 -d classes Main.java && "
                    "jar --create --file main.jar --main-class Main -C classes ."
                ),
            ),
            artifacts=("main.jar",),
            run=(
                "java",
                "-XX:-UsePerfData",
                "-XX:+UseSerialGC",
                "-Xss{stack_mb}m",
                "-Xmx{mem_mb}m",
                "-jar",
                "main.jar",
            ),
            build_wall_ms=60_000,
            build_memory_bytes=1 << 30,
        ),
    )
}


def file_extension(language_key: str) -> str:
    """语言的源文件扩展名（含点，如 .py），用于导出时按扩展名命名；未注册语言返回空串。"""
    lang = LANGUAGES.get(language_key)
    if lang is None:
        return ""
    return ("." + lang.source.rsplit(".", 1)[-1]) if "." in lang.source else ""
