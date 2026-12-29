"""统一 Ollama 地址配置（DEPLOY-BR-003）。

默认连本机 loopback；容器/演示部署用环境变量 `NAIL_MEDIA_OLLAMA_URL`
（例如 `http://ollama:11434`）指向 Ollama 服务，禁止在各处硬编码地址。
"""
from __future__ import annotations

import os

DEFAULT_BASE_URL = "http://127.0.0.1:11434"
ENV_NAME = "NAIL_MEDIA_OLLAMA_URL"
DEFAULT_TAG_MODEL = "qwen2.5vl:7b"


def base_url() -> str:
    """返回不带尾斜杠的 Ollama 基础地址。"""
    value = (os.environ.get(ENV_NAME) or "").strip()
    return (value or DEFAULT_BASE_URL).rstrip("/")


def chat_url() -> str:
    return base_url() + "/api/chat"


def tags_url() -> str:
    return base_url() + "/api/tags"


def tag_model() -> str:
    return (os.environ.get("NAIL_MEDIA_TAG_MODEL") or "").strip() or DEFAULT_TAG_MODEL
