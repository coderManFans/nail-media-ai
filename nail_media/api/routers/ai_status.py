"""D03 AI 能力检测：统一 Ollama 地址，在线真实推理、离线明确标识。

只读接口，不触发模型下载、不做真实推理；探测超时很短（默认 1 秒）。
响应只回传能力与地址，不回传任何凭证。
"""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3

import httpx
from fastapi import FastAPI

from nail_media.tool.llm.ollama_config import base_url, tag_model, tags_url

ONLINE_NOTICE = "AI 在线：Ollama 与打标模型已就绪，可执行 AI 打标与语义检索"
OFFLINE_NOTICE = ("AI 离线演示：未检测到 Ollama 或打标模型，可浏览演示数据与已生成标签；"
                  "AI 打标与语义检索需模型服务就绪后使用")
NO_TAG_MODEL_NOTICE = ("AI 离线演示：Ollama 已连接但未找到打标模型 {model}，"
                       "可浏览演示数据与已生成标签；拉取模型后自动恢复 AI 打标")


def probe_ollama(url: str | None = None, timeout: float = 1.0) -> dict:
    """探测 Ollama `/api/tags`；不可达返回 reachable=False 与可读原因。"""
    url = url or tags_url()
    try:
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client:
            response = client.get(url)
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:  # 网络/解析/状态码异常统一按不可达处理，不抛 500
        return {"reachable": False, "models": [], "error": type(exc).__name__}
    models = []
    for item in (payload.get("models") or []) if isinstance(payload, dict) else []:
        name = item.get("name") or item.get("model")
        if isinstance(name, str) and name:
            models.append(name)
    return {"reachable": True, "models": sorted(models), "error": ""}


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def semantic_search_available() -> bool:
    """语义检索需要 open_clip + torch；两者都装好才标记可用（权重缺失按需下载）。"""
    return _module_available("open_clip") and _module_available("torch")


def ocr_available() -> bool:
    from nail_media.tool.vision import ocr
    try:
        return bool(ocr.available())
    except Exception:
        return False


def face_available() -> bool:
    from nail_media.tool.vision import face
    try:
        return bool(face.available())
    except Exception:
        return False


def ocr_provider() -> str:
    """当前 OCR 后端（vision/rapidocr/unavailable），供前端识别跨平台适配结果。"""
    from nail_media.tool.vision import ocr
    try:
        return str(ocr.provider())
    except Exception:
        return "unavailable"


def face_provider() -> str:
    from nail_media.tool.vision import face
    try:
        return str(face.provider())
    except Exception:
        return "unavailable"


def editing_enabled() -> bool:
    from nail_media.service.editing.editing_service import feature_enabled
    try:
        return bool(feature_enabled())
    except Exception:
        return False


def _model_ready(model: str, models: list[str]) -> bool:
    """模型名匹配：`qwen2.5vl:7b` 与 `qwen2.5vl:7b` / `qwen2.5vl:latest` 视为就绪。"""
    wanted = model.strip().lower()
    if not wanted:
        return False
    base = wanted.split(":", 1)[0]
    for name in models:
        lowered = name.strip().lower()
        if lowered == wanted:
            return True
        if ":" not in wanted and lowered == base + ":latest":
            return True
    return False


def _demo_stats(root) -> dict:
    path = root / "catalog.sqlite3"
    stats = {"enabled": os.environ.get("NAIL_MEDIA_DEMO_MODE") == "1",
             "seeded": (root / "demo-seed.json").is_file(),
             "assets": 0, "tags": 0, "vectors": 0}
    if not path.is_file():
        return stats
    try:
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "crawler_assets" in tables:
                stats["assets"] = db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0]
            if "image_tags" in tables:
                stats["tags"] = db.execute("SELECT COUNT(*) FROM image_tags").fetchone()[0]
            if "image_vectors" in tables:
                stats["vectors"] = db.execute("SELECT COUNT(*) FROM image_vectors").fetchone()[0]
    except sqlite3.Error:
        pass
    return stats


def build_status(root, *, probe=None, timeout: float = 1.0) -> dict:
    probe = probe or probe_ollama
    model = tag_model()
    url = base_url()
    result = probe(tags_url(), timeout)
    reachable = bool(result.get("reachable"))
    models = list(result.get("models") or [])
    ready = reachable and _model_ready(model, models)
    if ready:
        mode, notice = "online", ONLINE_NOTICE
    elif reachable:
        mode, notice = "offline_demo", NO_TAG_MODEL_NOTICE.format(model=model)
    else:
        mode, notice = "offline_demo", OFFLINE_NOTICE
    return {
        "mode": mode,
        "notice": notice,
        "ollama": {
            "url": url,
            "reachable": reachable,
            "tagging_model": model,
            "tagging_ready": ready,
            "models": models,
        },
        "capabilities": {
            "ai_tagging": ready,
            "semantic_search": semantic_search_available(),
            "ocr_text": ocr_available(),
            "face_detection": face_available(),
            "editing": editing_enabled(),
        },
        "providers": {
            "ocr": ocr_provider(),
            "face": face_provider(),
        },
        "demo": _demo_stats(root),
    }


def register(app: FastAPI, ctx) -> None:
    @app.get("/api/ai/status")
    def ai_status():
        return build_status(ctx.root)
