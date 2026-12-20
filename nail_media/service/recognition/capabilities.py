"""V3 模型能力登记：多图输入能不能用，要显式判断，不能默认假设。

REC-BR-005 要求"先验证模型是否支持多图，不支持时降级为文字规则并记录降级原因"。
这里的登记表就是那个"先验证"的结果；`probe()` 是复核手段（真实调用一次，写入证据文件），
单测只用登记表，不联网。

为什么不用 `/api/show` 的 capabilities：Ollama 只报 `vision`，不区分"能看一张"和
"能看多张"，所以按模型名登记 + 可覆盖的环境变量更诚实：

    NAIL_MEDIA_MULTI_IMAGE_MODELS="qwen2.5vl:7b,qwen2.5vl:32b"

未登记 = 不支持 = 降级为文字规则（且必须记录原因），避免"以为传了参考图，其实模型只看了第一张"。
"""
from __future__ import annotations

import os

#: 实测/已验证支持多图输入的模型（见 evidence 里的 probe 结果）。
MULTI_IMAGE_MODELS = frozenset({
    "qwen2.5vl:7b",
    "qwen2.5vl:32b",
    "qwen2.5vl:72b",
    "llava:13b",
    "llava:34b",
})

ENV = "NAIL_MEDIA_MULTI_IMAGE_MODELS"
MAX_REFERENCE_IMAGES = 4


def known_models() -> frozenset[str]:
    override = os.environ.get(ENV)
    if override is None:
        return MULTI_IMAGE_MODELS
    return frozenset(item.strip() for item in override.split(",") if item.strip())


def supports_multi_image(model: str) -> bool:
    return (model or "").strip() in known_models()


def normalize_references(references) -> list:
    """参考图数量上限定死，避免一次塞十几张图把上下文挤爆。"""
    items = [item for item in (references or []) if item]
    return items[:MAX_REFERENCE_IMAGES]


def degradation_reason(model: str, references) -> str | None:
    """需要降级时返回稳定原因码；不需要降级返回 None。"""
    if not normalize_references(references):
        return None
    if supports_multi_image(model):
        return None
    return "MULTI_IMAGE_UNSUPPORTED"


def probe(model: str, *, client=None, images=()) -> dict:
    """真实调用一次多图请求，返回是否被接受（供人工复核登记表时使用）。

    `images` 传两张真实图片路径；调用方负责把结果写进证据文件，不要写进单测。
    """
    from nail_media.tool.llm import recognition_client
    if len(list(images)) < 2:
        raise ValueError("probe 需要至少两张图片")
    probe_images = list(images)[:2]
    payload = recognition_client.analyze(
        probe_images[0],
        prompt=("IMAGE_0 and IMAGE_1 are two nail photos. Reply with the JSON "
                "{'both_seen': true|false} and say what differs."),
        schema={"type": "object",
                "properties": {"both_seen": {"type": "boolean"},
                               "difference": {"type": "string"}},
                "required": ["both_seen"]},
        model=model, references=probe_images[1:], client=client)
    return {"model": model, "accepted": True, "answer": payload}