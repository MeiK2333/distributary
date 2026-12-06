"""各平台导出格式打包器：每个 build 函数把 ProblemData 组装成 zip 条目表。

格式规格依据（2026-12 调研，详见 AGENTS.md 导出条目）：
- Codeforces/Polygon: purplesyringa/problem-xml-specs 与真实包结构（tests 两位零填充
  无扩展名、答案 .a；time ms、memory 字节；checker/validator 源码在 files/）。
- QDUOJ: QingdaoU/OnlineJudge problem/views/admin.py（顶层编号目录 1/、
  testcase/N.in|.out、problem.json 字段、time ms / memory MB）。
- Hydro: hydro-dev/Hydro problem.ts 与官方文档（problem.yaml + problem_zh.md +
  testdata/ + config.yaml，time 秒 / memory MiB，C++ checker 默认扩展名 .cc）。
- DMOJ: DMOJ/docs problem_format（init.yml 的 test_cases、points；自定义 checker
  仅 Python；题面与时限不随数据包）。
- UOJ: UniversalOJ/UOJ-System uoj-data-lib.php（zip 根平铺 input<N>.in|.out +
  ex_ 前缀样例、problem.conf、time 秒 / memory MB）。
- LibreOJ/SYZOJ: syzoj/syzoj utility.js 与 help.ejs（平铺 <n>.in|.ans、data.yml
  subtasks、spj_<lang>.<ext>；时限在站点设置，不随包）。
- ICPC/Kattis/DOMjudge: icpc.io 与 kattis.com 的 legacy-icpc 规范（problem.yaml +
  problem_statement/problem.tex + data/{sample,secret}/<n>.in|.ans +
  submissions/accepted/；DOMjudge 手册确认直接接受该包，可叠加 domjudge-problem.ini）。
- HUSTOJ: zhblue/hustoj problem_import_xml.php（FPS XML：fps/item、测试数据明文
  test_input/test_output、time 秒 / memory MB）。
- Vijos(vj4)/jd4: vijos/jd4 case.py（zip 内 config.yaml 的 cases 列表，路径任意，
  time 带单位字符串 / memory MiB 字符串 / score 整数）。
- CMS: cms-dev/cms italy_yaml loader（task.yaml + statement/ + input|output/
  input<N>.txt；time 浮点秒 / memory MiB；题面仅 PDF、checker 须静态链接可执行，
  两者不随包）。
- SDUTOJ: 用户提供的站点上传格式（data<N>.in|.out 平铺 + spj.<cpp|java|py>；
  题面与限额在站点侧设置）。

平台差异导致的已知局限（在导出页卡片文案中同步说明）：
- 各平台只随包携带 testlib C++ checker/validator；其它语言的资源只做物理放置或不导出。
- Polygon/DMOJ/LOJ/UOJ/CMS 等的题面、时限等部分元数据不随数据包（或形态受限），需导入后手动补。
- Lemon 谱系无公开的导入包格式，不提供导出。
"""

import json
from collections.abc import Callable
from xml.sax import saxutils

from distributary.api.views.export_data import (
    ProblemData,
    asset_extension,
    yaml_str,
)


def _text_html(text: str) -> str:
    return f"<p>{saxutils.escape(text).replace(chr(10), '<br />')}</p>"


# ---- Codeforces（Polygon Linux 包形态）----


def _polygon_type(language: str) -> str | None:
    """Polygon 源文件 type；只登记确认度高的 C++，其它语言返回 None（不登记）。"""
    return "cpp.g++" if language == "cpp" else None


def _polygon_statement(data: ProblemData) -> tuple[str, str]:
    """题面转成最简 HTML（平台不消费 Markdown）；返回 (path, html)。"""
    p = data.problem
    sections = [
        ("Description", p.description),
        ("Input Format", p.input_description),
        ("Output Format", p.output_description),
        ("Hint", p.hint),
    ]
    body = "".join(
        f"<h2>{saxutils.escape(name)}</h2>{_text_html(text or '')}"
        for name, text in sections
        if text
    )
    html = (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        f"<title>{saxutils.escape(p.title)}</title></head>"
        f"<body><h1>{saxutils.escape(p.title)}</h1>{body}</body></html>"
    )
    return "statements/english/problem.html", html


def build_codeforces(data: ProblemData) -> dict[str, bytes]:
    """Polygon 风格包：problem.xml + tests/NN(.a) + files/ + solutions/。

    非拍题面 TeX：题面以 HTML 形态放 statements/english/problem.html。
    """
    p = data.problem
    entries: dict[str, bytes] = {}

    tests = [t for t in data.tests if t.in_bytes is not None]
    test_lines = "\n".join('        <test method="manual"/>' for _ in tests)
    statement_path, statement_html = _polygon_statement(data)

    memory_bytes = max(1, p.memory_limit) * 1024
    problem_xml = f"""<?xml version="1.0" encoding="utf-8" standalone="no"?>
<problem short-name="{saxutils.escape(p.display_id, {'"': "&quot;"})}" revision="1">
    <names>
        <name language="english" main="true" value="{saxutils.escape(p.title)}"/>
    </names>
    <statements>
        <statement charset="UTF-8" language="english" mathjax="false"
                   path="{statement_path}" type="text/html"/>
    </statements>
    <judging input-file="" output-file="">
        <testset name="tests">
            <time-limit>{max(1, p.time_limit)}</time-limit>
            <memory-limit>{memory_bytes}</memory-limit>
            <test-count>{len(tests)}</test-count>
            <input-path-pattern>tests/%02d</input-path-pattern>
            <answer-path-pattern>tests/%02d.a</answer-path-pattern>
            <tests>
{test_lines}
            </tests>
        </testset>
    </judging>
</problem>
"""
    entries["problem.xml"] = problem_xml.encode("utf-8")
    entries[statement_path] = statement_html.encode("utf-8")

    for index, test in enumerate(tests, start=1):
        entries[f"tests/{index:02d}"] = test.in_bytes or b""
        if test.ans_bytes is not None:
            entries[f"tests/{index:02d}.a"] = test.ans_bytes

    # 源码统一放 files/；仅 C++ 资产登记进 problem.xml 的 assets（type 映射保守）
    executables: list[str] = []
    assets: list[str] = []
    for stem, asset in (
        ("check", data.checker),
        ("val", data.validator),
        ("gen", data.generator),
    ):
        if asset is None or _polygon_type(asset.language) is None:
            continue
        path = f"files/{stem}.cpp"
        entries[path] = asset.code.encode("utf-8")
        executables.append(
            "            <executable>\n"
            f'                <source path="{path}" type="cpp.g++"/>\n'
            "            </executable>"
        )
    if data.checker is not None and _polygon_type(data.checker.language) is not None:
        entries["check.cpp"] = data.checker.code.encode("utf-8")
        assets.append(
            '        <checker type="testlib">\n'
            '            <source path="files/check.cpp" type="cpp.g++"/>\n'
            '            <copy path="check.cpp"/>\n'
            "        </checker>"
        )
    if (
        data.validator is not None
        and _polygon_type(data.validator.language) is not None
    ):
        assets.append(
            "        <validators>\n"
            "            <validator>\n"
            '                <source path="files/val.cpp" type="cpp.g++"/>\n'
            "            </validator>\n"
            "        </validators>"
        )
    solutions = [s for s in data.solvers if _polygon_type(s.language) is not None]
    if solutions:
        solution_assets = []
        for index, solver in enumerate(solutions):
            path = f"solutions/std{'' if index == 0 else index}.cpp"
            entries[path] = solver.code.encode("utf-8")
            tag = "main" if solver.standard else "accepted"
            solution_assets.append(
                f'            <solution tag="{tag}">\n'
                f'                <source path="{path}" type="cpp.g++"/>\n'
                "            </solution>"
            )
            executables.append(
                "            <executable>\n"
                f'                <source path="{path}" type="cpp.g++"/>\n'
                "            </executable>"
            )
        assets.append(
            "        <solutions>\n"
            + "\n".join(solution_assets)
            + "\n        </solutions>"
        )

    if executables or assets:
        files_xml = ""
        if executables:
            files_xml += (
                "    <files>\n        <executables>\n"
                + "\n".join(executables)
                + "\n        </executables>\n    </files>\n"
            )
        if assets:
            files_xml += "    <assets>\n" + "\n".join(assets) + "\n    </assets>\n"
        # 把 files/assets 两个节点插到 </problem> 之前（保持 schema 顺序不严格也无碍）
        problem_xml = entries["problem.xml"].decode("utf-8")
        problem_xml = problem_xml.replace("</problem>", files_xml + "</problem>")
        entries["problem.xml"] = problem_xml.encode("utf-8")

    for name, content in data.attachments:
        entries[f"files/{name}"] = content
    return entries


# ---- QDUOJ ----

_QDUOJ_LANG = {"cpp": "C++", "python": "Python3", "java": "Java"}


def build_qduoj(data: ProblemData) -> dict[str, bytes]:
    """QDUOJ 导入包：顶层编号目录 1/，problem.json + testcase/N.in|.out。"""
    p = data.problem
    root = "1"
    entries: dict[str, bytes] = {}
    cases: list[dict] = []
    for index, test in enumerate(data.tests, start=1):
        if test.in_bytes is None or test.ans_bytes is None:
            continue  # .in/.out 必须成对
        in_name = f"{index}.in"
        out_name = f"{index}.out"
        entries[f"{root}/testcase/{in_name}"] = test.in_bytes
        entries[f"{root}/testcase/{out_name}"] = test.ans_bytes
        # ACM 赛制分数被 QDUOJ 忽略，导出器惯例统一写 100；OI 用测试点分值（0 兜底 1）
        score = 100 if p.style == "acm" else max(1, test.score)
        cases.append({"score": score, "input_name": in_name, "output_name": out_name})

    def rich(text: str) -> dict:
        fmt = "markdown" if p.format == "markdown" else "html"
        return {"format": fmt, "value": text}

    checker = data.checker
    problem_json = {
        "display_id": p.display_id,
        "title": p.title,
        "description": rich(p.description),
        "input_description": rich(p.input_description),
        "output_description": rich(p.output_description),
        "hint": rich(p.hint),
        "test_case_score": cases,
        # 限制：time ms / memory MB，QDUOJ 范围 1..60000 / 1..10240
        "time_limit": min(60000, max(1, p.time_limit)),
        "memory_limit": min(10240, max(1, p.memory_limit // 1024)),
        # 文本样例：取 sample 标记的测试点内容
        "samples": [
            {
                "input": (t.in_bytes or b"").decode("utf-8", "replace"),
                "output": (t.ans_bytes or b"").decode("utf-8", "replace"),
            }
            for t in data.tests
            if t.sample
        ],
        "template": {},
        "spj": (
            {"code": checker.code, "language": _QDUOJ_LANG.get(checker.language)}
            if checker is not None and checker.language in _QDUOJ_LANG
            else None
        ),
        "rule_type": "ACM" if p.style == "acm" else "OI",
        "source": "",
        "answers": [],
        "tags": [],
    }
    entries[f"{root}/problem.json"] = json.dumps(
        problem_json, ensure_ascii=False, indent=2
    ).encode("utf-8")
    return entries


# ---- Hydro ----


def _hydro_time(ms: int) -> str:
    seconds = ms / 1000
    return f"{seconds:g}s"


def build_hydro(data: ProblemData) -> dict[str, bytes]:
    """Hydro 包：problem.yaml + problem_zh.md + testdata/ + additional_file/。"""
    p = data.problem
    entries: dict[str, bytes] = {}

    statement = p.description or ""
    if p.input_description:
        statement += f"\n\n## 输入格式\n\n{p.input_description}"
    if p.output_description:
        statement += f"\n\n## 输出格式\n\n{p.output_description}"
    if p.hint:
        statement += f"\n\n## 提示\n\n{p.hint}"
    entries["problem_zh.md"] = statement.encode("utf-8")

    config_lines = [
        f"time: {_hydro_time(max(1, p.time_limit))}",
        f"memory: {max(1, p.memory_limit // 1024)}m",
    ]
    checker = data.checker
    if checker is not None:
        ext = ".cc" if checker.language == "cpp" else asset_extension(checker.language)
        entries["testdata/chk" + ext] = checker.code.encode("utf-8")
        if checker.language == "cpp":
            config_lines.append("checker_type: testlib")
        config_lines.append(f"checker: chk{ext}")

    index = 0
    for test in data.tests:
        if test.in_bytes is None or test.ans_bytes is None:
            continue  # Hydro 自动识别要求 in/out 成对
        index += 1
        entries[f"testdata/{index}.in"] = test.in_bytes
        entries[f"testdata/{index}.out"] = test.ans_bytes

    problem_yaml = f"title: {yaml_str(p.title)}\n"
    # config.yaml 显式带上时空限制（time 秒 / memory MiB），SPJ 时追加 checker
    entries["testdata/config.yaml"] = ("\n".join(config_lines) + "\n").encode("utf-8")
    entries["problem.yaml"] = problem_yaml.encode("utf-8")

    for name, content in data.attachments:
        entries[f"additional_file/{name}"] = content
    return entries


# ---- DMOJ ----


def build_dmoj(data: ProblemData) -> dict[str, bytes]:
    """DMOJ 数据包：init.yml（test_cases 列表）+ 平铺 <code>.<n>.in|.out。"""
    p = data.problem
    entries: dict[str, bytes] = {}
    cases_yaml: list[str] = []
    n = 0
    for test in data.tests:
        if test.in_bytes is None or test.ans_bytes is None:
            continue
        n += 1
        in_name = f"{p.display_id}.{n}.in"
        out_name = f"{p.display_id}.{n}.out"
        entries[in_name] = test.in_bytes
        entries[out_name] = test.ans_bytes
        # points: 0 在 DMOJ 表示 pretest；无分值时兜底 1
        points = test.score if test.score > 0 else 1
        cases_yaml.append(f"- {{in: {in_name}, out: {out_name}, points: {points}}}")

    init_lines = ["test_cases:"]
    if data.generator is not None:
        ext = asset_extension(data.generator.language)
        entries[f"gen{ext}"] = data.generator.code.encode("utf-8")
        init_lines += [f"generator: gen{ext}", "  compiler_time_limit: 60"]
    init_lines += cases_yaml
    entries["init.yml"] = ("\n".join(init_lines) + "\n").encode("utf-8")
    return entries


# ---- UOJ ----


def build_uoj(data: ProblemData) -> dict[str, bytes]:
    """UOJ 数据包：zip 根平铺 problem.conf + input<N>.in|.out + ex_ 样例。"""
    p = data.problem
    entries: dict[str, bytes] = {}
    standard = [t for t in data.tests if not t.sample]
    samples = [t for t in data.tests if t.sample]

    n_tests = 0
    for test in standard:
        if test.in_bytes is None or test.ans_bytes is None:
            continue
        n_tests += 1
        entries[f"input{n_tests}.in"] = test.in_bytes
        entries[f"input{n_tests}.out"] = test.ans_bytes
    n_ex = 0
    for test in samples:
        if test.in_bytes is None or test.ans_bytes is None:
            continue
        n_ex += 1
        entries[f"ex_input{n_ex}.in"] = test.in_bytes
        entries[f"ex_input{n_ex}.out"] = test.ans_bytes

    conf_lines = [
        "use_builtin_judger on",
        # 标准比对用内置 ncmp；SPJ 见 chk.*（仅 C++ 能随包携带）
        "use_builtin_checker ncmp",
        f"n_tests {n_tests}",
        f"n_ex_tests {n_ex}",
        f"n_sample_tests {n_ex}",
        "input_pre input",
        "input_suf in",
        "output_pre input",
        "output_suf out",
        # UOJ 单位：time 秒 / memory MB / output MB
        f"time_limit {max(1, p.time_limit) / 1000:g}",
        f"memory_limit {max(1, p.memory_limit // 1024)}",
        "output_limit 64",
    ]
    checker = data.checker
    if checker is not None and checker.language == "cpp":
        entries["chk.cpp"] = checker.code.encode("utf-8")
        # 有随包 chk.cpp 时不写 use_builtin_checker，UOJ 会现场编译 chk
        conf_lines.remove("use_builtin_checker ncmp")
    if data.validator is not None and data.validator.language == "cpp":
        entries["val.cpp"] = data.validator.code.encode("utf-8")
    solvers = [s for s in data.solvers if s.language == "cpp"]
    for index, solver in enumerate(solvers):
        stem = "std" if solver.standard else f"std{index + 2}"
        entries[f"{stem}.cpp"] = solver.code.encode("utf-8")

    entries["problem.conf"] = ("\n".join(conf_lines) + "\n").encode("utf-8")
    return entries


# ---- LibreOJ（SYZOJ）----


def build_loj(data: ProblemData) -> dict[str, bytes]:
    """LOJ 数据包：平铺 <n>.in|.ans + data.yml（单一 subtask、总分 100）。"""
    entries: dict[str, bytes] = {}
    case_ids: list[str] = []
    index = 0
    for test in data.tests:
        if test.in_bytes is None or test.ans_bytes is None:
            continue
        index += 1
        entries[f"{index}.in"] = test.in_bytes
        entries[f"{index}.ans"] = test.ans_bytes
        case_ids.append(str(index))

    spj_language = {"cpp": "cpp", "python": "py", "java": "java"}
    checker = data.checker
    data_yaml = [
        "subtasks:",
        "  - score: 100",
        "    type: sum",
        f"    cases: [{', '.join(case_ids)}]",
        "inputFile: '#.in'",
        "outputFile: '#.ans'",
    ]
    if checker is not None and checker.language in spj_language:
        lang = spj_language[checker.language]
        ext = asset_extension(checker.language)
        entries[f"spj_{lang}{ext}"] = checker.code.encode("utf-8")
        data_yaml += [
            "specialJudge:",
            f"  language: {lang}",
            f"  fileName: spj_{lang}{ext}",
        ]
    entries["data.yml"] = ("\n".join(data_yaml) + "\n").encode("utf-8")
    return entries


# ---- ICPC / Kattis / DOMjudge（problem package，legacy-icpc 子集）----


def _tex_escape(text: str) -> str:
    """LaTeX 特殊字符转义（把任意文本放进 TeX 正文段落里）。"""
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    # \textbackslash 自身含反斜杠，先处理再转义其余（避免二次转义生成的 \& 等）
    escaped = text.replace("\\", "\x00")
    for char, sub in replacements.items():
        if char != "\\":
            escaped = escaped.replace(char, sub)
    return escaped.replace("\x00", r"\textbackslash{}")


def build_icpc(data: ProblemData) -> dict[str, bytes]:
    """ICPC problem package（legacy-icpc）：problem.yaml + TeX 题面 +
    data/{sample,secret}/ + submissions/accepted/ + domjudge-problem.ini。

    规范的题面只认 TeX/PDF（Markdown 不合法）；本平台的 testlib checker 与
    validator 的调用约定与 ICPC 的 output/input validator 不同，不随包导出。
    """
    p = data.problem
    entries: dict[str, bytes] = {}

    sections = [
        ("Description", p.description),
        ("Input", p.input_description),
        ("Output", p.output_description),
        ("Hint", p.hint),
    ]
    tex = [f"\\problemname{{{_tex_escape(p.title)}}}"]
    for name, text in sections:
        if text:
            tex.append(f"\n\\section*{{{name}}}\n{_tex_escape(text)}")
    entries["problem_statement/problem.tex"] = ("\n".join(tex) + "\n").encode("utf-8")

    yaml_lines = [
        "problem_format_version: legacy-icpc",
        f"name: {yaml_str(p.title)}",
        "license: public domain",
        "limits:",
        f"  memory: {max(1, p.memory_limit // 1024)}",
        # 标准比对用内置 validator；本平台 checker 与 ICPC output validator 约定不同，不带
    ]
    entries["problem.yaml"] = ("\n".join(yaml_lines) + "\n").encode("utf-8")

    samples = []
    secret_n = 0
    for test in data.tests:
        if test.in_bytes is None or test.ans_bytes is None:
            continue
        if test.sample:
            samples.append(test)
        else:
            secret_n += 1
            entries[f"data/secret/{secret_n}.in"] = test.in_bytes
            entries[f"data/secret/{secret_n}.ans"] = test.ans_bytes
    for index, test in enumerate(samples, start=1):
        entries[f"data/sample/{index}.in"] = test.in_bytes or b""
        entries[f"data/sample/{index}.ans"] = test.ans_bytes or b""

    for index, solver in enumerate(data.solvers, start=1):
        ext = asset_extension(solver.language)
        entries[f"submissions/accepted/sol{'' if index == 1 else index}{ext}"] = (
            solver.code.encode("utf-8")
        )

    ini_lines = [
        f"name = {p.title}",
        f"timelimit = {max(1, -(-p.time_limit // 1000))}",  # ceil 到整秒
    ]
    entries["domjudge-problem.ini"] = ("\n".join(ini_lines) + "\n").encode("utf-8")

    for name, content in data.attachments:
        entries[f"attachments/{name}"] = content
    return entries


# ---- HUSTOJ（FPS XML）----


def _cdata(text: str) -> str:
    """CDATA 包裹；内容里出现 ]]> 时拆开写。"""
    return f"<![CDATA[{text.replace(']]>', ']]]]><![CDATA[>')}]]>"


def build_hustoj(data: ProblemData) -> dict[str, bytes]:
    """FPS XML：fps/item 结构，测试数据以 test_input/test_output 明文嵌入。"""
    p = data.problem
    item = [
        f"    <title>{_cdata(p.title)}</title>",
        f'    <time_limit unit="ms">{max(1, p.time_limit)}</time_limit>',
        f'    <memory_limit unit="mb">{max(1, p.memory_limit // 1024)}</memory_limit>',
        f"    <description>{_cdata(p.description)}</description>",
        f"    <input>{_cdata(p.input_description)}</input>",
        f"    <output>{_cdata(p.output_description)}</output>",
    ]
    if data.checker is not None:
        item.append(
            f'    <spj language="{_QDUOJ_LANG.get(data.checker.language, "C++")}">'
            f"{_cdata(data.checker.code)}</spj>"
        )
    for test in data.tests:
        if test.sample and test.in_bytes is not None:
            item.append(
                f"    <sample_input>{_cdata((test.in_bytes or b'').decode('utf-8', 'replace'))}</sample_input>"
            )
            item.append(
                f"    <sample_output>{_cdata((test.ans_bytes or b'').decode('utf-8', 'replace'))}</sample_output>"
            )
    for test in data.tests:
        if test.in_bytes is None or test.ans_bytes is None:
            continue
        item.append(
            f"    <test_input>{_cdata(test.in_bytes.decode('utf-8', 'replace'))}</test_input>"
        )
        item.append(
            f"    <test_output>{_cdata(test.ans_bytes.decode('utf-8', 'replace'))}</test_output>"
        )
    item.append(f"    <hint>{_cdata(p.hint)}</hint>")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<fps version="1.1">\n  <item>\n'
        + "\n".join(item)
        + "\n  </item>\n</fps>\n"
    )
    return {"fps.xml": xml.encode("utf-8")}


# ---- Vijos（vj4 / jd4）----


def build_vijos(data: ProblemData) -> dict[str, bytes]:
    """jd4 数据包：zip 内 config.yaml 的 cases 列表 + input/output 文本文件。"""
    p = data.problem
    entries: dict[str, bytes] = {}
    case_lines: list[str] = []
    index = 0
    for test in data.tests:
        if test.in_bytes is None or test.ans_bytes is None:
            continue
        index += 1
        in_name = f"input{index}.txt"
        out_name = f"output{index}.txt"
        entries[in_name] = test.in_bytes
        entries[out_name] = test.ans_bytes
        case_lines += [
            f"  - input: {in_name}",
            f"    output: {out_name}",
            f"    time: {max(1, p.time_limit) / 1000:g}s",
            f"    memory: {max(1, p.memory_limit // 1024)}m",
            f"    score: {max(1, test.score)}",
        ]
    entries["config.yaml"] = ("cases:\n" + "\n".join(case_lines) + "\n").encode("utf-8")
    return entries


# ---- CMS（italy_yaml）----


def build_cms(data: ProblemData) -> dict[str, bytes]:
    """CMS task 目录（italy_yaml loader）：task.yaml + input|output/input<N>.txt。

    CMS 题面仅支持 PDF、checker 须为静态链接可执行文件，两者不随包导出。
    """
    p = data.problem
    entries: dict[str, bytes] = {}
    n_input = 0
    public: list[str] = []
    for test in data.tests:
        if test.in_bytes is None or test.ans_bytes is None:
            continue
        n_input += 1
        entries[f"input/input{n_input - 1}.txt"] = test.in_bytes
        entries[f"output/output{n_input - 1}.txt"] = test.ans_bytes
        if test.sample:
            public.append(str(n_input - 1))

    public_testcases = ",".join(public) if public else ""
    task_yaml = [
        f"name: {yaml_str(p.display_id.lower())}",
        f"title: {yaml_str(p.title)}",
        f"n_input: {n_input}",
        "score_mode: max_tokened_last",
        "token_mode: infinite",
        f"time_limit: {max(1, p.time_limit) / 1000:g}",
        f"memory_limit: {max(1, p.memory_limit // 1024)}",
        'infile: ""',
        'outfile: ""',
        f'public_testcases: "{public_testcases}"',
        "total_value: 100.0",
    ]
    entries["task.yaml"] = ("\n".join(task_yaml) + "\n").encode("utf-8")
    return entries


# ---- SDUTOJ ----

_SDUTOJ_EXT = {"cpp": "cpp", "java": "java", "python": "py"}


def build_sdutoj(data: ProblemData) -> dict[str, bytes]:
    """SDUTOJ 数据包：平铺 data<N>.in|.out（从 1 连续）+ SPJ 源码 spj.<cpp|java|py>。

    只携带测试数据与 SPJ 源码，题面与限额在站点侧设置。
    """
    entries: dict[str, bytes] = {}
    index = 0
    for test in data.tests:
        if test.in_bytes is None or test.ans_bytes is None:
            continue
        index += 1
        entries[f"data{index}.in"] = test.in_bytes
        entries[f"data{index}.out"] = test.ans_bytes
    checker = data.checker
    if checker is not None and checker.language in _SDUTOJ_EXT:
        entries[f"spj.{_SDUTOJ_EXT[checker.language]}"] = checker.code.encode("utf-8")
    return entries


def register_platform_formats(
    register: Callable[[str, str, Callable[[ProblemData], dict[str, bytes]]], None],
) -> None:
    """把全部平台格式注册进 export.py 的 FORMATS（key、label、build）。"""
    register("codeforces", "codeforces", build_codeforces)
    register("qduoj", "qduoj", build_qduoj)
    register("hydro", "hydro", build_hydro)
    register("dmoj", "dmoj", build_dmoj)
    register("uoj", "uoj", build_uoj)
    register("loj", "loj", build_loj)
    register("icpc", "icpc", build_icpc)
    register("hustoj", "hustoj", build_hustoj)
    register("vijos", "vijos", build_vijos)
    register("cms", "cms", build_cms)
    register("sdutoj", "sdutoj", build_sdutoj)
