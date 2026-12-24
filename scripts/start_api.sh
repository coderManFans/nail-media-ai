#!/usr/bin/env bash
# 工作台 API 统一启动脚本：自动加载 COS 凭证 + 写权限 + 编辑能力开关。
# 用法：bash scripts/start_api.sh
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -f "$HOME/.cos_env" ]; then
  # shellcheck disable=SC1091
  source "$HOME/.cos_env"
else
  echo "警告：未找到 ~/.cos_env，COS 凭证不可用（云端上传/删除会失败）" >&2
fi

export NAIL_MEDIA_ENABLE_WRITES=1
export NAIL_MEDIA_EDITING_ENABLED=1

exec .venv/bin/python -m uvicorn nail_media.api:app --host 127.0.0.1 --port 8000
