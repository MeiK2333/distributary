#!/usr/bin/env bash
# 从 Docker 镜像导出 rootfs，供 river 沙盒使用。
# cpp rootfs 会附带 scripts/testlib.h（装到 /usr/include/testlib.h），
# 供 testlib 版 generator/validator/checker 以 #include <testlib.h> 构建。
# 用法: scripts/build-rootfs.sh <image> [--name <lang>] [--force]
set -euo pipefail

usage() {
  echo "usage: $0 <image> [--name <name>] [--force]" >&2
  exit 2
}

image=""
name=""
force=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --name)
      [[ $# -ge 2 ]] || usage
      name="$2"
      shift 2
      ;;
    --force)
      force=1
      shift
      ;;
    *)
      [[ -z "$image" ]] || usage
      image="$1"
      shift
      ;;
  esac
done
[[ -n "$image" ]] || usage
[[ $EUID -ne 0 ]] || { echo "error: 必须以普通用户执行（沙盒会把当前 uid 映射为 root，root 解包会破坏属主）" >&2; exit 1; }

name="${name:-$(echo "$image" | tr '/:' '--')}"
rootfs_base="${DISTRIBUTUTARY_ROOTFS_DIR:-$HOME/.local/share/distributary/rootfs}"
target="$rootfs_base/$name"

# --force 删除前校验目标路径位于 rootfs 根目录下
if [[ -e "$target" ]]; then
  if [[ "$force" -ne 1 ]]; then
    echo "error: $target 已存在，如需覆盖请加 --force" >&2
    exit 1
  fi
  case "$(realpath "$target")" in
    "$rootfs_base"/*) rm -rf "$target" ;;
    *) echo "error: $target 不在 rootfs 根目录 $rootfs_base 下，拒绝删除" >&2; exit 1 ;;
  esac
fi

mkdir -p "$rootfs_base"
tmp_container="distributary-rootfs-$$"
cleanup() { docker rm -f "$tmp_container" >/dev/null 2>&1 || true; }
trap cleanup EXIT

docker create --name "$tmp_container" "$image" >/dev/null
mkdir -p "$target"
docker export "$tmp_container" | tar -xp --no-same-owner -C "$target"

# cpp 语言附带 testlib.h，构建时 g++ 从 /usr/include 找到它
if [[ "$name" == "cpp" ]]; then
  install -Dm644 "$(dirname "$0")/testlib.h" "$target/usr/include/testlib.h"
fi

# PATH 取自镜像的 Config.Env，缺省回退常见默认值
docker_path="$(docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$image" \
  | sed -n 's/^PATH=//p' | tail -n 1)"
docker_path="${docker_path:-/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin}"

cat > "$target/meta.json" <<EOF
{"envs": {"PATH": "$docker_path", "HOME": "/work"}}
EOF

echo "rootfs 已写入 $target"
