"""仓库约定测试：把原先写在 AGENTS.md 里、可机器检验的规则固化为测试。

这里每条测试对应一条曾经靠文字描述维护的约定；文字说明已从 AGENTS.md 删除，
由本文件强制执行。
"""

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"


def iter_source_files() -> list[Path]:
    return sorted(SRC_ROOT.rglob("*.py"))


def test_gitignore_keeps_local_docs_out_of_repo() -> None:
    """AGENTS.md / PLAN.md / 本地脚本不入库。"""
    content = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (
        "AGENTS.md",
        "PLAN.md",
        "scripts/after-rebuild.sh",
        "scripts/seed/",
    ):
        assert pattern in content, f".gitignore 应包含 {pattern}"


def test_no_module_level_docstrings_in_src() -> None:
    """模块职责说明不入代码：src 下 py 文件不写模块级 docstring。

    唯一豁免 export_platforms.py：其 docstring 记录外部平台格式的调研出处与
    已知局限（不可约减的外部事实，改该文件时必须随文件可见）。
    """
    allowed = {"src/distributary/api/views/export_platforms.py"}
    offenders: list[str] = []
    for path in iter_source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if (
            tree.body
            and isinstance(tree.body[0], ast.Expr)
            and isinstance(tree.body[0].value, ast.Constant)
            and isinstance(tree.body[0].value.value, str)
        ):
            offenders.append(str(path.relative_to(REPO_ROOT)))
    offenders = [p for p in offenders if p not in allowed]
    assert not offenders, f"src 下不允许模块级 docstring：{offenders}"


def test_banned_capabilities_do_not_reappear() -> None:
    """明确不支持的能力与迁移工具不得出现在代码里（交互题 / 数据库迁移）。"""
    banned = ("interactor", "alembic")
    offenders: list[str] = []
    for path in iter_source_files():
        text = path.read_text(encoding="utf-8").lower()
        for word in banned:
            if word in text:
                offenders.append(f"{path.relative_to(REPO_ROOT)}: {word}")
    assert not offenders, f"禁词出现：{offenders}"


def test_all_models_inherit_timestamp_mixin() -> None:
    """新模型一律继承 TimestampMixin，自动获得 created_at / updated_at。"""
    tree = ast.parse(
        (SRC_ROOT / "distributary" / "core" / "models.py").read_text(encoding="utf-8")
    )
    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        base_names = {
            base.id if isinstance(base, ast.Name) else base.attr for base in node.bases
        }
        if "Base" in base_names and "TimestampMixin" not in base_names:
            offenders.append(node.name)
    assert not offenders, f"模型必须继承 TimestampMixin：{offenders}"


def test_source_files_are_utf8() -> None:
    """所有源码文件必须是合法 UTF-8。"""
    for path in [*iter_source_files(), *(REPO_ROOT / "tests").rglob("*.py")]:
        path.read_text(encoding="utf-8")


def test_worker_never_imports_api() -> None:
    """依赖方向固定为 api → core ← worker，worker 不反向 import api。"""
    offenders: list[str] = []
    for path in (SRC_ROOT / "distributary" / "worker").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(name.startswith("distributary.api") for name in names):
                offenders.append(path.relative_to(REPO_ROOT).as_posix())
    assert not offenders, f"worker 不允许 import api：{offenders}"


def test_web_frontend_never_hardcodes_backend_address() -> None:
    """前端一律写相对路径走 Vite 代理，不直连后端地址（vite.config.ts 除外）。"""
    offenders: list[str] = []
    for path in (REPO_ROOT / "web" / "src").rglob("*"):
        if path.suffix not in {".ts", ".vue", ".js", ".json"}:
            continue
        if "127.0.0.1:8000" in path.read_text(encoding="utf-8"):
            offenders.append(path.relative_to(REPO_ROOT).as_posix())
    assert not offenders, f"前端代码不允许硬编码后端地址：{offenders}"


def test_web_pnpm_overrides_are_intentional() -> None:
    """web/pnpm-workspace.yaml 的 vue RC 通道与 typescript-native-bridge override
    是有意选择，不允许被「修复」掉。"""
    content = (REPO_ROOT / "web" / "pnpm-workspace.yaml").read_text(encoding="utf-8")
    for needle in ("typescript-native-bridge",):
        assert needle in content, f"pnpm overrides 被改动：缺少 {needle}"
