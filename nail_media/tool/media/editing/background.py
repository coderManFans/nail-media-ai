"""background_remove：本地 rembg 前景分割并输出透明 PNG（EDIT2-BR-005）。

语义：
- 依赖 rembg + 显式本地权重（缺失时 MODEL_UNAVAILABLE）；
- foreground 像素 RGB 必须与输入完全一致；alpha = 原 alpha × mask；
- mask 空间形状不符、低置信度、空 mask 或几乎全覆盖 → QUALITY_FAILED 拒绝，不伪造结果；
- 导出 JPEG 与透明背景冲突由 recipe 校验和 display_export 拒绝，要求用户改用 png/webp。
"""
from __future__ import annotations

from typing import Any, Mapping

import numpy as np
from PIL import Image

from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import (
    ToolContext,
    ToolFailure,
    load_image,
    write_output,
)
from nail_media.tool.media.vision import segmentation

SPEC = ToolSpec(
    id="background_remove",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {},
        "required": [],
    },
    resource_class="ai",
    timeout_seconds=90,
)

MIN_MASK_RATIO = 0.02
MAX_MASK_RATIO = 0.98
MIN_MASK_CONFIDENCE = 0.6


class MaskRejected(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def available() -> tuple[bool, str | None]:
    return segmentation.available()


def normalize_mask(mask: Any, width: int, height: int) -> np.ndarray:
    if mask is None:
        raise MaskRejected("mask_missing", "分割未返回 alpha mask")
    array = np.asarray(mask, dtype=np.float32)
    if array.ndim == 3:
        array = array[..., 0]
    if array.shape != (height, width):
        raise MaskRejected("mask_shape_mismatch",
                           f"mask 尺寸 {array.shape} 与图片 {(height, width)} 不一致")
    if not np.isfinite(array).all():
        raise MaskRejected("mask_not_finite", "mask 含非法数值")
    return np.clip(array, 0.0, 1.0)


def validate_mask(mask: Any, width: int, height: int, confidence: Any) -> dict[str, Any]:
    try:
        conf = float(confidence)
    except (TypeError, ValueError):
        conf = 0.0
    if not np.isfinite(conf) or conf < MIN_MASK_CONFIDENCE:
        raise MaskRejected("mask_low_confidence",
                           f"mask 置信度 {conf:.2f} 低于阈值 {MIN_MASK_CONFIDENCE}")
    array = normalize_mask(mask, width, height)
    ratio = float(array.mean())
    if ratio <= MIN_MASK_RATIO:
        raise MaskRejected("mask_empty", "mask 为空（没有可用前景）")
    if ratio >= MAX_MASK_RATIO:
        raise MaskRejected("mask_full", "mask 几乎覆盖整图，无法分离背景")
    return {"mask": array, "ratio": ratio, "confidence": conf}


def _rejected(code: str, message: str) -> ToolResult:
    return ToolResult(status="FAILED", error_code="QUALITY_FAILED",
                      message=f"{code}: {message}",
                      metrics={"detail_code": code})


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    ctx.check()
    image, icc = load_image(ctx.resolve(artifact.relative_path))
    width, height = image.size
    try:
        predicted = segmentation.predict_alpha(image)
    except segmentation.SegmentationUnavailable as error:
        raise ToolFailure("MODEL_UNAVAILABLE", str(error)) from None
    try:
        validated = validate_mask(predicted.get("mask"), width, height,
                                  predicted.get("confidence"))
    except MaskRejected as error:
        return _rejected(error.code, error.message)
    ctx.check()
    mask = validated["mask"]
    rgba = image.convert("RGBA")
    alpha_source = np.asarray(rgba.getchannel("A"), dtype=np.float32)
    alpha = np.round(alpha_source * mask).astype(np.uint8)
    output = rgba.copy()
    output.putalpha(Image.fromarray(alpha, mode="L"))
    out = write_output(ctx, output, fmt="png", icc_profile=icc)
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={
            "width": out.width,
            "height": out.height,
            "mask_ratio": round(validated["ratio"], 4),
            "foreground_ratio": round(float((mask > 0.5).mean()), 4),
            "confidence": validated["confidence"],
            "adapter": predicted.get("adapter"),
        },
    )
