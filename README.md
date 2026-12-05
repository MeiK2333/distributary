# distributary

## 开发命令

以下命令均在项目根目录下执行。评测沙盒要求 Linux 环境，且 worker 进程必须运行在 delegated cgroup 中。

### 依赖安装

```bash
uv sync          # 安装 Python 依赖
uv add <pkg>     # 新增依赖
```

Python 依赖统一用 uv 管理，不要直接用 pip。`river-sandbox` 仅提供 Linux wheel，非 Linux 平台 `uv sync` 失败属预期。

### 后端（FastAPI）

```bash
uv run uvicorn distributary.api.main:app
```

配置经 pydantic-settings 读取 `DISTRIBUTUTARY_` 前缀环境变量 / 根目录 `.env`，模板见 `.env.template`。

### 评测服务（Celery worker）

```bash
systemd-run --user --scope -p Delegate=yes -- uv run celery -A distributary.worker.app worker --pool=threads -c <N>
```

- `systemd-run` 包装是硬前提，worker 需要 delegated cgroup（river 自带 `river.doctor()` 检查，启动时 fail-fast）。
- broker / result backend 为 Redis，默认 `redis://127.0.0.1:6379/{0,1}`（db 0 / db 1），可用 `DISTRIBUTUTARY_BROKER_URL` / `DISTRIBUTUTARY_RESULT_BACKEND` 覆盖。

### 前端（`web/` 目录下执行）

```bash
pnpm install      # 安装依赖
pnpm dev          # 开发服务器（/api、/healthz 代理到 http://127.0.0.1:8000）
pnpm build        # 构建（含 type-check）
pnpm type-check   # 类型检查（vue-tsc）
pnpm lint         # 检查（oxlint + ESLint）
pnpm format       # 格式化（oxfmt）
```

### 测试

```bash
uv run pytest                                    # 常规测试
systemd-run --user --scope -p Delegate=yes -- uv run pytest   # 真沙盒测试（sandbox marker）
```

真沙盒测试带 `sandbox` marker，不在 delegated cgroup 或 rootfs 缺失时自动 skip。

### Lint / 格式化（Python）

```bash
uv run ruff format src tests
uv run ruff check --select I --fix src tests
```

Python 代码修改后必须执行这两条。

### 评测环境（rootfs）

```bash
scripts/build-rootfs.sh <image> [--name <lang>] [--force]
```

已构建语言：

```bash
scripts/build-rootfs.sh python:3.12-slim --name python
scripts/build-rootfs.sh gcc:latest --name cpp
scripts/build-rootfs.sh eclipse-temurin:21-jdk-noble --name java
```

rootfs 默认存放在 `~/.local/share/distributary/rootfs/<lang>`（`DISTRIBUTUTARY_ROOTFS_DIR` 可覆盖）。升级 `scripts/testlib.h` 后需重建 cpp rootfs。
