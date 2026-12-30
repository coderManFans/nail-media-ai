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
            "radius": {"type": "integer", "minimum": 1, "maximum": 20},
            "feather": {"type": "number", "minimum": 0, "maximum": 20},
        },
        "required": [],
    },
    resource_class="ai",
    timeout_seconds=90,
)

MIN_SUBJECT_RATIO = 0.02
MAX_SUBJECT_RATIO = 0.98
MAX_FOREGROUND_CHANGE_RATIO = 0.02


def foreground_change_ratio(before, after, mask, feather: float = 0.0) -> float:
    """前景内部核心区中发生显著变化的像素占比（羽化过渡带不计入）。"""
    import numpy as np

    core = (np.asarray(mask) >= 0.9).astype("uint8")
    if feather and feather > 0:
        kernel_size = max(3, int(round(feather * 3)) * 2 + 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
        core = cv2.erode(core, kernel)
    core = core.astype(bool)
    if not core.any():
        return 0.0
    diff = np.abs(np.asarray(after, dtype=np.float32) - np.asarray(before, dtype=np.float32))
    changed = diff.max(axis=-1) > 2.0
    return float(changed[core].mean())


def blur_composite(rgb, mask, sigma: float, feather: float):
    """只在背景（mask<1）区域模糊，mask 边缘按 feather 羽化。"""
    import numpy as np

    array = np.asarray(rgb, dtype=np.float32)
    blurred = cv2.GaussianBlur(array, (0, 0), sigmaX=sigma, sigmaY=sigma)
    soft_mask = mask
    if feather > 0:
        soft_mask = cv2.GaussianBlur(mask, (0, 0), sigmaX=feather, sigmaY=feather)
    m = soft_mask[..., None]
    return np.clip(array * m + blurred * (1.0 - m), 0.0, 255.0)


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
    has_strength = "strength" in params
    has_radius = "radius" in params
    if has_strength == has_radius:
        raise ToolFailure("INVALID_PARAMS", "background_blur 需要且只能指定 strength 或 radius 之一")
    strength = float(params["strength"]) if has_strength else None
    radius = int(params["radius"]) if has_radius else None
    sigma = strength if has_strength else float(radius)
    feather = float(params.get("feather", 4))
    width, height = image.size

    mask = foreground.subject_mask(path)
    if mask is None:
        return noop_result(artifact, reason="未检测到手部主体，背景虚化已跳过",
                           metrics={"reason": "未检测到手部主体",
                                    "strength": strength, "radius": radius,
                                    "feather": feather, "foreground_ratio": 0.0})
    mask = np.asarray(mask, dtype=np.float32)
    if mask.shape != (height, width):
        mask = foreground._resize_mask(mask, width, height)
    mask = np.clip(mask, 0.0, 1.0)
    ratio = float((mask > 0.5).mean())
    if ratio < MIN_SUBJECT_RATIO:
        return noop_result(artifact, reason="未检测到手部主体，背景虚化已跳过",
                           metrics={"reason": "未检测到手部主体",
                                    "strength": strength, "radius": radius,
                                    "feather": feather, "foreground_ratio": round(ratio, 4)})
    if ratio > MAX_SUBJECT_RATIO:
        return noop_result(artifact, reason="整张图都被识别为主体，无需虚化",
                           metrics={"reason": "整张图都被识别为主体",
                                    "strength": strength, "radius": radius,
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
    composite = blur_composite(rgb, mask, sigma, feather)
    result = Image.fromarray(np.round(composite).astype("uint8"), "RGB")
    change_ratio = foreground_change_ratio(
        array, np.asarray(result, dtype=np.float32), mask, feather)
    if alpha is not None:
        result.putalpha(alpha)
    if change_ratio > MAX_FOREGROUND_CHANGE_RATIO:
        return ToolResult(
            status="FAILED", error_code="QUALITY_FAILED",
            message=f"前景区域变化率 {change_ratio:.4f} 超过上限 {MAX_FOREGROUND_CHANGE_RATIO}",
            metrics={"detail_code": "foreground_changed",
                     "foreground_change_ratio": round(change_ratio, 4)})
    ctx.check()
    out = write_output(ctx, result, fmt="png", icc_profile=icc)
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={
            "strength": strength,
            "radius": radius,
            "feather": feather,
            "foreground_ratio": round(ratio, 4),
            "blurred_ratio": round(1.0 - ratio, 4),
            "foreground_change_ratio": round(change_ratio, 4),
        },
    )
