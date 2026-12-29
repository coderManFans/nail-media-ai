#!/usr/bin/env bash
# 容器入口：首次启动在独立 demo 数据卷初始化演示数据（样例图片 + 聚类），然后启动 API。
# 已有数据（demo-seed.json 或 catalog.sqlite3 有素材）时跳过，重启不丢数据（DEPLOY-BR-002）。
set -euo pipefail

ROOT="${NAIL_MEDIA_ROOT:-/app/runtime/media-library}"
SEED_DIR="${NAIL_MEDIA_DEMO_SEED_DIR:-/app/demo/seed/images}"

if [ "${NAIL_MEDIA_DEMO_SEED:-1}" = "1" ] && [ -d "$SEED_DIR" ]; then
  if [ ! -f "$ROOT/demo-seed.json" ] && [ ! -f "$ROOT/catalog.sqlite3" ]; then
    echo "[entrypoint] 初始化演示数据：$SEED_DIR -> $ROOT"
    python -m nail_media.service.demo.seed --root "$ROOT" --seed-dir "$SEED_DIR" \
      || echo "[entrypoint] 演示数据初始化失败，继续启动；可稍后重试同一命令" >&2
  else
    echo "[entrypoint] 检测到已有数据卷，跳过演示数据初始化：$ROOT"
  fi
fi

exec "$@"
