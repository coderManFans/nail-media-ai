"""background_blur：只保留手部/美甲主体清晰，背景高斯虚化（EDIT1-BR-011）。

主体遮罩来自本机 Vision 前景实例遮罩（foreground.py）；系统不支持时明确 MODEL_UNAVAILABLE。
未检测到主体、主体过小或几乎占满整图 → SKIPPED，不报错、不伪造结果；不改变尺寸，中间产物无损 PNG。
"""
from __future__ import annotations

from typing import Any, Mapping

from PIL import Image

from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import (
    ToolContext,
    ToolFailure,
    load_image,
    noop_result,
    write_output,
)
from nail_media.tool.vision import foreground

try:  # 可选依赖：pyproject 的 editing extra
    import cv2

    HAS_CV2 = True
except ImportError:                                        # pragma: no cover
    cv2 = None
    HAS_CV2 = False

SPEC = ToolSpec(
    id="background_blur",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "strength": {"type": "number", "minimum": 1, "maximum": 30},
            "feather": {"type": "number", "minimum": 0, "maximum": 20},
        },
        "required": ["strength"],
    },
    resource_class="ai",
    timeout_seconds=90,
)

MIN_SUBJECT_RATIO = 0.02
MAX_SUBJECT_RATIO = 0.98


def available() -> tuple[bool, str | None]:
    if not HAS_CV2:
        return False, "缺少依赖 opencv-python-headless（pip install '.[editing]'）"
    return foreground.available()


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    if not HAS_CV2:                                        # pragma: no cover
        raise ToolFailure("MODEL_UNAVAILABLE", "缺少依赖 opencv-python-headless")
    import numpy as np

    ctx.check()
    path = ctx.resolve(artifact.relative_path)
    image, icc = load_image(path)
    strength = float(params["strength"])
    feather = float(params.get("feather", 4))
    width, height = image.size

    mask = foreground.subject_mask(path)
    if mask is None:
        return noop_result(artifact, reason="未检测到手部主体，背景虚化已跳过",
                           metrics={"reason": "未检测到手部主体", "strength": strength,
                                    "feather": feather, "foreground_ratio": 0.0})
    mask = np.asarray(mask, dtype=np.float32)
    if mask.shape != (height, width):
        mask = foreground._resize_mask(mask, width, height)
    mask = np.clip(mask, 0.0, 1.0)
    ratio = float((mask > 0.5).mean())
    if ratio < MIN_SUBJECT_RATIO:
        return noop_result(artifact, reason="未检测到手部主体，背景虚化已跳过",
                           metrics={"reason": "未检测到手部主体", "strength": strength,
                                    "feather": feather, "foreground_ratio": round(ratio, 4)})
    if ratio > MAX_SUBJECT_RATIO:
        return noop_result(artifact, reason="整张图都被识别为主体，无需虚化",
                           metrics={"reason": "整张图都被识别为主体", "strength": strength,
                                    "feather": feather, "foreground_ratio": round(ratio, 4)})

    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        alpha = rgba.getchannel("A")
        rgb = rgba.convert("RGB")
    else:
        alpha = None
        rgb = image.convert("RGB")
    array = np.asarray(rgb, dtype=np.float32)
    ctx.check()
    blurred = cv2.GaussianBlur(array, (0, 0), sigmaX=strength, sigmaY=strength)
    soft_mask = mask
    if feather > 0:
        soft_mask = cv2.GaussianBlur(mask, (0, 0), sigmaX=feather, sigmaY=feather)
    m = soft_mask[..., None]
    composite = np.clip(array * m + blurred * (1.0 - m), 0.0, 255.0)
    result = Image.fromarray(np.round(composite).astype("uint8"), "RGB")
    if alpha is not None:
        result.putalpha(alpha)
    ctx.check()
    out = write_output(ctx, result, fmt="png", icc_profile=icc)
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={
            "strength": strength,
            "feather": feather,
            "foreground_ratio": round(ratio, 4),
            "blurred_ratio": round(1.0 - ratio, 4),
        },
    )
