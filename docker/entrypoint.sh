#!/usr/bin/env bash
# 容器入口：首次启动在独立 demo 数据卷初始化演示数据（样例图片 + 聚类），然后启动 API。
# 已有数据（demo-seed.json 或 catalog.sqlite3 有素材）时跳过，重启不丢数据（DEPLOY-BR-002）。
set -euo pipefail

ROOT="${NAIL_MEDIA_ROOT:-/app/runtime/media-library}"
SEED_DIR="${NAIL_MEDIA_DEMO_SEED_DIR:-/app/demo/seed/images}"
DB="$ROOT/catalog.sqlite3"

if [ "${NAIL_MEDIA_DEMO_SEED:-1}" = "1" ] && [ -d "$SEED_DIR" ]; then
  if [ ! -f "$ROOT/demo-seed.json" ] && [ ! -f "$DB" ]; then
    echo "[entrypoint] 初始化演示数据：$SEED_DIR -> $ROOT"
    python -m nail_media.service.demo.seed --root "$ROOT" --seed-dir "$SEED_DIR" \
      || echo "[entrypoint] 演示数据初始化失败，继续启动；可稍后重试同一命令" >&2
  else
    echo "[entrypoint] 检测到已有数据卷，跳过演示数据初始化：$ROOT"
  fi
fi

# 素材加工（第 2 期智能编辑）开关打开时补建编辑域表：演示环境同时是验收/测试环境，
# 缺表会让 /api/editing/* 直接 500。迁移自带备份、幂等（已建表则 noop）。
case "$(printf '%s' "${NAIL_MEDIA_EDITING_ENABLED:-0}" | tr '[:upper:]' '[:lower:]')" in
  1|true|yes|on)
    if [ -f "$DB" ]; then
      echo "[entrypoint] 素材加工已开启，检查编辑域迁移（001/002）"
      python -m nail_media.repository.editing_migration --db "$DB" --root "$ROOT" \
        || echo "[entrypoint] 编辑域 001 迁移失败，/api/editing/* 可能不可用" >&2
      python -m nail_media.repository.editing_migration --db "$DB" --root "$ROOT" --phase2 \
        || echo "[entrypoint] 编辑域 002 迁移失败，智能方案接口可能不可用" >&2
    else
      echo "[entrypoint] 素材加工已开启但没有 $DB，跳过编辑域迁移" >&2
    fi
    # 素材加工 worker：规划与执行都靠它，否则任务/计划永远停在待处理。
    # 单机单 worker，持生产锁；--once 空闲即退出，所以用简单看护循环持续拉起。
    # 默认随开关一起启动，NAIL_MEDIA_EDITING_WORKER=0 可关。
    if [ "${NAIL_MEDIA_EDITING_WORKER:-1}" = "1" ]; then
      echo "[entrypoint] 启动素材加工 worker（看护循环）"
      (
        while true; do
          python -m nail_media.task.editing_worker --root "$ROOT" --once || true
          sleep 2
        done
      ) &
    fi
    ;;
esac

exec "$@"
