#!/usr/bin/env bash
# 素材加工模型安装/校验脚本（EDIT1-BR-004）。
#
# 默认 --check：只读离线检查，不联网、不改任何文件。
# 联网动作必须显式给出参数（运行前请确认已获授权）：
#   --download-super-resolution  下载 Real-ESRGAN 权重到 runtime/models/super_resolution 并校验 sha256
#
# 约定：
#   - 权重 sha256/大小来自仓库根 models.lock.json（唯一锁），校验不过直接删除并失败；
#   - 只写 runtime/models/ 下的权重文件，不修改项目主环境、不装 python 包；
#   - 运行时（API/worker）绝不自动下载，缺权重即 MODEL_UNAVAILABLE。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODEL_DIR="${NAIL_MEDIA_MODEL_DIR:-${REPO_ROOT}/runtime/models/super_resolution}"
LOCK_FILE="${REPO_ROOT}/models.lock.json"
MODE="check"

usage() {
  cat <<'USAGE'
用法：scripts/editing_model_setup.sh [--check | --download-super-resolution]

  --check                        默认。检查权重是否存在且 sha256 匹配（不联网）
  --download-super-resolution    显式联网下载 Real-ESRGAN x2/x4 权重并校验
  -h, --help                     显示帮助
USAGE
}

for arg in "$@"; do
  case "$arg" in
    --check) MODE="check" ;;
    --download-super-resolution) MODE="download" ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数：$arg" >&2; usage >&2; exit 2 ;;
  esac
done

if [ ! -f "$LOCK_FILE" ]; then
  echo "缺少 models.lock.json：$LOCK_FILE" >&2
  exit 1
fi

# 用 python3 读锁文件（不依赖 jq）
read_lock() {
  python3 - "$LOCK_FILE" "$1" "$2" <<'PY'
import json, sys
lock_path, field, index = sys.argv[1], sys.argv[2], int(sys.argv[3])
data = json.load(open(lock_path, encoding="utf-8"))
print(data["models"][index][field])
PY
}

file_sha256() {
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    python3 -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"
  fi
}

COUNT="$(python3 -c 'import json,sys;print(len(json.load(open(sys.argv[1],encoding="utf-8"))["models"]))' "$LOCK_FILE")"
STATUS=0

echo "模型目录：$MODEL_DIR"
for ((i = 0; i < COUNT; i++)); do
  NAME="$(read_lock filename "$i")"
  SHA="$(read_lock sha256 "$i")"
  BYTES="$(read_lock bytes "$i")"
  URL="$(read_lock url "$i")"
  TARGET="$MODEL_DIR/$NAME"

  if [ "$MODE" = "download" ]; then
    mkdir -p "$MODEL_DIR"
    if [ -f "$TARGET" ] && [ "$(file_sha256 "$TARGET")" = "$SHA" ]; then
      echo "已存在且校验通过：$NAME"
      continue
    fi
    echo "下载 $NAME ← $URL"
    TMP="$TARGET.part"
    curl -fL --retry 3 -o "$TMP" "$URL"
    ACTUAL="$(file_sha256 "$TMP")"
    SIZE="$(wc -c < "$TMP" | tr -d ' ')"
    if [ "$ACTUAL" != "$SHA" ] || [ "$SIZE" != "$BYTES" ]; then
      echo "校验失败：$NAME sha=$ACTUAL size=${SIZE}（期望 $SHA / ${BYTES}），已删除" >&2
      rm -f "$TMP"
      exit 1
    fi
    mv "$TMP" "$TARGET"
    echo "已安装并校验：$NAME"
  fi

  if [ ! -f "$TARGET" ]; then
    echo "缺失：${NAME}（需要 --download-super-resolution）"
    STATUS=1
  elif [ "$(file_sha256 "$TARGET")" != "$SHA" ]; then
    echo "校验失败：$NAME sha256 不匹配（可能被替换或损坏）"
    STATUS=1
  else
    echo "ok：$NAME"
  fi
done

if [ "$MODE" = "check" ]; then
  if [ "$STATUS" -eq 0 ]; then
    echo "全部权重就绪。"
  else
    echo "有缺失或校验失败的权重；运行：scripts/editing_model_setup.sh --download-super-resolution"
  fi
fi
exit "$STATUS"
