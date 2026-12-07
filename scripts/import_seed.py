"""把 scripts/seed/ 下的种子题目导入运行中的 distributary 实例。

全程走 HTTP API（登录 → 建题 → 代码资源 → 等编译 → 上传测试点 → 全量执行），
与前端操作同一条链路。约定：solver.cpp 是标程，其余 solver.* 都是普通 solver
（期望 AC），extra_solvers.json 里声明的按期望判定导入；checker.cpp 存在即
special judge。用法：

    uv run python scripts/import_seed.py --base-url http://127.0.0.1:8000 \
        --username admin --password 123456
"""

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SEED_DIR = Path(__file__).resolve().parent / "seed"
# 文件后缀 -> 平台语言 key（core/languages.py）
EXT_LANGUAGE = {".cpp": "cpp", ".py": "python", ".java": "java"}
# API 根前缀（views/__init__.py 的 api_router prefix）
API_PREFIX = "/api"
# 单个资源等编译 / 一批执行等的上限（秒）
COMPILE_TIMEOUT = 300
BATCH_TIMEOUT = 600
POLL_INTERVAL = 2

BASE_URL = "http://127.0.0.1:8000"


class ApiError(RuntimeError):
    pass


def api(
    method: str,
    path: str,
    *,
    token: str | None = None,
    json_body: dict | None = None,
    files: dict[str, tuple[str, bytes]] | None = None,
) -> dict:
    """一次 JSON / multipart 请求，非 2xx 抛 ApiError，返回解析后的 JSON。"""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    body = None
    if files is not None:
        boundary = "----distributary-seed"
        parts: list[bytes] = []
        for field, (filename, data) in files.items():
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{field}"; '
                    f'filename="{filename}"\r\n'
                    "Content-Type: application/octet-stream\r\n\r\n"
                ).encode()
                + data
                + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif json_body is not None:
        body = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    # base-url 来自命令行参数
    request = Request(
        BASE_URL + API_PREFIX + path, data=body, headers=headers, method=method
    )
    try:
        with urlopen(request, timeout=120) as response:
            data = response.read()
        return json.loads(data) if data else {}
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise ApiError(f"{exc.code} {method} {path}: {detail}") from exc


def wait_compiled(base: str, kind: str, asset_id: int, token: str) -> dict:
    """轮询资源直到编译有结论：compiled=true 通过；false 且已有 stderr 即失败。"""
    deadline = time.monotonic() + COMPILE_TIMEOUT
    while time.monotonic() < deadline:
        asset = api("GET", f"{base}/{kind}/{asset_id}", token=token)
        if asset["compiled"]:
            return asset
        # 未编译时 stderr 恒为空串；出现内容说明构建已结束且失败
        if asset["stderr"]:
            return asset
        time.sleep(POLL_INTERVAL)
    raise ApiError(f"{kind} #{asset_id} 编译等待超时")


def import_problem(
    directory: Path,
    token: str,
    *,
    start_id: int | None = None,
    mark_template: bool = False,
) -> None:
    meta = json.loads((directory / "problem.json").read_text(encoding="utf-8"))
    # 重跑友好：同名旧题先删（不存在就忽略 404）
    try:
        api("DELETE", f"/problems/{meta['display_id']}", token=token)
    except ApiError as exc:
        if "404" not in str(exc):
            raise
    has_checker = (directory / "checker.cpp").exists()
    problem = api(
        "POST",
        "/problems",
        token=token,
        json_body={**meta, "mode": "special" if has_checker else "standard"},
    )
    base = f"/problems/{problem['display_id']}"
    print(f"[{problem['display_id']}] 题目已创建（mode={problem['mode']}）")

    # 代码资源：generator / validator / checker / solvers，建完统一等编译
    assets: list[tuple[str, int]] = []

    def create_asset(kind: str, path: Path, **extra: object) -> None:
        payload = {
            "language": EXT_LANGUAGE[path.suffix],
            "code": path.read_text(encoding="utf-8"),
            **extra,
        }
        out = api("POST", f"{base}/{kind}", token=token, json_body=payload)
        assets.append((kind, out["id"]))

    create_asset("generator", directory / "generator.cpp")
    if (directory / "validator.cpp").exists():
        create_asset("validator", directory / "validator.cpp")
    if has_checker:
        create_asset("checker", directory / "checker.cpp")
    # 标程固定 solver.cpp；其余 solver.* 期望 AC；extra_solvers.json 按声明的期望导入。
    # API 规定新建（未编译）solver 不能直接 standard，编译通过后再 PATCH 置标程
    standard = directory / "solver.cpp"
    create_asset("solver", standard, standard=False, expected="AC")
    for path in sorted(directory.glob("solver.*")):
        if path != standard:
            create_asset("solver", path, standard=False, expected="AC")
    extras = directory / "extra_solvers.json"
    if extras.exists():
        for item in json.loads(extras.read_text(encoding="utf-8")):
            create_asset(
                "solver",
                directory / item["file"],
                standard=False,
                expected=item["expected"],
            )

    for kind, asset_id in assets:
        asset = wait_compiled(base, kind, asset_id, token)
        if not asset["compiled"]:
            raise ApiError(
                f"[{problem['display_id']}] {kind} #{asset_id} 编译未通过："
                f"{asset['stderr'][:2000]}"
            )
    # 标程置位：solver.cpp 已编译，现在才能过 API 的 standard 校验
    solver_cpp_id = next(asset_id for kind, asset_id in assets if kind == "solver")
    api(
        "PATCH",
        f"{base}/solver/{solver_cpp_id}",
        token=token,
        json_body={"standard": True},
    )
    print(f"[{problem['display_id']}] {len(assets)} 个代码资源编译通过，标程已置位")

    # 测试点：tests/<n>.in / <n>.ans 成对上传
    pairs = sorted((directory / "tests").glob("*.in"))
    for in_path in pairs:
        ans_path = in_path.with_suffix(".ans")
        api(
            "POST",
            f"{base}/tests/upload",
            token=token,
            files={
                "input": (in_path.name, in_path.read_bytes()),
                "output": (ans_path.name, ans_path.read_bytes()),
            },
        )
    print(f"[{problem['display_id']}] {len(pairs)} 个测试点已上传")

    # 全量执行，等批次终态
    run = api("POST", f"{base}/tests/execute-all", token=token)
    deadline = time.monotonic() + BATCH_TIMEOUT
    while time.monotonic() < deadline:
        batch = api("GET", f"{base}/tests/execute-all/{run['run_id']}", token=token)
        if batch["status"] == "incomplete":
            time.sleep(POLL_INTERVAL)
            continue
        if batch["status"] != "ok":
            raise ApiError(
                f"[{problem['display_id']}] 批量执行未通过：{batch['error']}"
            )
        print(f"[{problem['display_id']}] 全量执行通过（run {run['run_id'][:8]}…）")
        # 可选收尾：重编号 display_id、标记为模板题
        patches: dict[str, object] = {}
        if start_id is not None:
            patches["display_id"] = str(start_id)
        if mark_template:
            patches["template"] = True
        if patches:
            api(
                "PATCH",
                f"/problems/{problem['display_id']}",
                token=token,
                json_body=patches,
            )
            print(
                f"[{problem['display_id']}] 已改为 display_id="
                f"{patches.get('display_id', problem['display_id'])}"
                + ("，并标记为模板题" if mark_template else "")
            )
        return
    raise ApiError(f"[{problem['display_id']}] 批量执行等待超时")


def main() -> None:
    global BASE_URL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", required=True)
    parser.add_argument(
        "--start-id",
        type=int,
        default=None,
        help="导入完成后把 display_id 依次重编号为 start-id, start-id+1, …",
    )
    parser.add_argument(
        "--template",
        action="store_true",
        help="导入完成后把题目标记为模板题（新用户注册时自动复制一份）",
    )
    args = parser.parse_args()
    BASE_URL = args.base_url.rstrip("/")

    token = api(
        "POST",
        "/auth/login",
        json_body={"username": args.username, "password": args.password},
    )["access_token"]

    problems = sorted(path for path in SEED_DIR.iterdir() if path.is_dir())
    print(f"导入 {len(problems)} 道种子题目：{[p.name for p in problems]}")
    for index, directory in enumerate(problems):
        import_problem(
            directory,
            token,
            start_id=args.start_id + index if args.start_id is not None else None,
            mark_template=args.template,
        )


if __name__ == "__main__":
    try:
        main()
    except ApiError as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        sys.exit(1)
