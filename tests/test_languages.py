import string

from distributary.core.languages import LANGUAGES

_KNOWN_PLACEHOLDERS = {"mem_mb", "stack_mb"}


def test_registered_languages() -> None:
    assert set(LANGUAGES) == {"python", "cpp", "java"}


def test_run_placeholders_are_known() -> None:
    for language in LANGUAGES.values():
        for part in language.run:
            names = {name for _, name, _, _ in string.Formatter().parse(part) if name}
            assert names <= _KNOWN_PLACEHOLDERS, (language.key, part)


def test_build_commands_are_usable() -> None:
    for language in LANGUAGES.values():
        assert language.build, language.key
        assert language.build_wall_ms > 0
        assert language.build_memory_bytes > 0
        # 有产物的语言必须给出产物名，否则运行阶段没有可执行的文件
        assert language.artifacts or language.source
