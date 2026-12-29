"""V3 模型适配器：把 Skill 提示词 + 目标图（可选参考图）发给本地 Ollama。

只负责传输与 JSON 解析；不做规则判断（规则在 recognition_validator）。
参考图按 `IMAGE_1..n` 顺序附加，目标图固定 `IMAGE_0`。
"""
import base64
import io
import json

import httpx
from PIL import Image

from nail_media.tool.llm.ollama_config import chat_url


def _encode(path):
    with Image.open(path) as image:
        image.thumbnail((1024, 1024))
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=90)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def build_body(prompt, schema, model, images):
    return {"model": model, "stream": False, "format": schema,
            "options": {"temperature": 0, "num_predict": 1024},
            "messages": [{"role": "user", "content": prompt, "images": images}]}


def analyze(path, *, prompt, schema, model="qwen2.5vl:7b", references=(), client=None):
    """返回 dict 候选；网络/解析错误原样抛出，由服务层记录 failed。"""
    images = [_encode(path)] + [_encode(item) for item in references]
    body = build_body(prompt, schema, model, images)

    def request(c):
        response = c.post(chat_url(), json=body)
        response.raise_for_status()
        return json.loads(response.json()["message"]["content"])

    if client is not None:
        return request(client)
    with httpx.Client(timeout=180, trust_env=False) as c:
        return request(c)