#!/usr/bin/env bash
set -euo pipefail
MODE=${1:---check}
case "$MODE" in
 --check) uname -m; python3 --version; command -v ollama || true; curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:11434/api/tags || true; ;;
 --install-cpu) python3 -m venv .venv-editing; .venv-editing/bin/python -m pip install 'Pillow>=10,<13' 'opencv-python-headless>=4.10,<5' 'jsonschema>=4,<5'; ;;
 --install-ai) test -x .venv-editing/bin/python; .venv-editing/bin/python -m pip install 'mediapipe>=0.10,<0.11' 'rembg[cpu]>=2,<3'; ;;
 --pull-vlm) command -v ollama; ollama pull "${NAIL_EDITING_VLM:-qwen2.5vl:7b}"; ;;
 *) echo 'Usage: --check | --install-cpu | --install-ai | --pull-vlm' >&2; exit 2;;
esac
