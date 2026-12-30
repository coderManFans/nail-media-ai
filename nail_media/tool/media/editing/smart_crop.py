"""smart_crop：根据手部/甲面候选区域智能构图（EDIT2-BR-005）。

语义：
- 依赖 MediaPipe adapter（缺失时 MODEL_UNAVAILABLE，不伪造检测）；
- 纳入全部可见手部/甲面候选 bbox，加 padding 后按目标比例扩边；
- 低置信度、多手无法同时容纳、足甲、遮挡、越界或目标比例超界 → 返回 NEEDS_MANUAL_CROP
  （SKIPPED + 明确原因，不猜测、不裁剪）；
- 仅按像素裁剪，不改原图与前景像素。
"""
from __future__ import annotations

import math
from typing import Any, Mapping

from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import (
    ToolContext,
    ToolFailure,
    load_image,
    write_output,
)
from nail_media.tool.media.vision import hand_detection

SPEC = ToolSpec(
    id="smart_crop",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "ratio": {"enum": ["1:1", "3:4", "9:16"]},
            "padding": {"type": "number", "minimum": 0.05, "maximum": 0.4},
        },
        "required": ["ratio", "padding"],
    },
    resource_class="ai",
    timeout_seconds=90,
)

RATIO_VALUES = {"1:1": (1, 1), "3:4": (3, 4), "9:16": (9, 16)}
MIN_HAND_CONFIDENCE = 0.5


def available() -> tuple[bool, str | None]:
    return hand_detection.available()


def _manual(artifact: ImageArtifact, code: str, detail: str) -> ToolResult:
    message = f"NEEDS_MANUAL_CROP：{detail}，请人工裁剪"
    return ToolResult(
        status="SKIPPED",
        artifact=artifact,
        metrics={
            "reason": "NEEDS_MANUAL_CROP",
            "needs_manual_crop": True,
            "detail_code": code,
            "detail": detail,
            "width": artifact.width,
            "height": artifact.height,
        },
        warnings=(message,),
    )


def _check_box(box: Mapping[str, Any], width: int, height: int) -> tuple[int, int, int, int]:
    x, y = int(box["x"]), int(box["y"])
    w, h = int(box["width"]), int(box["height"])
    if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > width or y + h > height:
        raise ValueError("检测框越界或尺寸不合法")
    return x, y, w, h


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    ctx.check()
    ratio_key = str(params["ratio"])
    padding = float(params["padding"])
    if ratio_key not in RATIO_VALUES:
        raise ToolFailure("INVALID_PARAMS", f"不支持的比例：{ratio_key}")
    image, icc = load_image(ctx.resolve(artifact.relative_path))
    width, height = image.size
    try:
        detected = hand_detection.detect(image)
    except hand_detection.HandDetectionUnavailable as error:
        raise ToolFailure("MODEL_UNAVAILABLE", str(error)) from None
    if not isinstance(detected, Mapping) or not isinstance(detected.get("hands"), list):
        raise ToolFailure("MODEL_UNAVAILABLE", "手部检测返回结构不合法")
    hands = detected["hands"]
    if not hands:
        return _manual(artifact, "no_hands", "未检测到手部或甲面候选区域")

    boxes: list[tuple[int, int, int, int]] = []
    for hand in hands:
        if not isinstance(hand, Mapping):
            raise ToolFailure("MODEL_UNAVAILABLE", "手部检测结果项不合法")
        if bool(hand.get("foot")):
            return _manual(artifact, "foot", "检测到足部候选，智能构图不自动猜测")
        if bool(hand.get("occluded")):
            return _manual(artifact, "occluded", "手部/甲面被遮挡，无法保证包含全部区域")
        confidence = float(hand.get("confidence", 0.0))
        if confidence < MIN_HAND_CONFIDENCE:
            return _manual(artifact, "low_confidence",
                           f"检测置信度 {confidence:.2f} 低于阈值 {MIN_HAND_CONFIDENCE}")
        try:
            boxes.append(_check_box(hand["bbox"], width, height))
            for nail in hand.get("nail_boxes") or []:
                boxes.append(_check_box(nail, width, height))
        except (KeyError, TypeError, ValueError):
            return _manual(artifact, "invalid_box", "检测框越界或尺寸不合法")
    if not boxes:
        return _manual(artifact, "no_hands", "未检测到有效手部或甲面候选区域")

    x0 = min(box[0] for box in boxes)
    y0 = min(box[1] for box in boxes)
    x1 = max(box[0] + box[2] for box in boxes)
    y1 = max(box[1] + box[3] for box in boxes)
    pad = int(math.ceil(max(x1 - x0, y1 - y0) * padding))
    px0, py0, px1, py1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    if px0 < 0 or py0 < 0 or px1 > width or py1 > height:
        return _manual(artifact, "padding_out_of_bounds",
                       "加入 padding 后超出图片边界，无法在不裁掉候选区域的前提下构图")

    padded_w, padded_h = px1 - px0, py1 - py0
    rw, rh = RATIO_VALUES[ratio_key]
    if padded_w / padded_h >= rw / rh:
        target_w = padded_w
        target_h = int(math.ceil(padded_w * rh / rw))
    else:
        target_h = padded_h
        target_w = int(math.ceil(padded_h * rw / rh))
    if target_w > width or target_h > height:
        return _manual(artifact, "target_ratio_out_of_bounds",
                       f"目标比例 {ratio_key} 超出图片可用范围")

    center_x = (px0 + px1) / 2
    center_y = (py0 + py1) / 2
    crop_x = int(round(center_x - target_w / 2))
    crop_y = int(round(center_y - target_h / 2))
    crop_x = max(0, min(crop_x, width - target_w))
    crop_y = max(0, min(crop_y, height - target_h))
    if (crop_x > px0 or crop_y > py0 or crop_x + target_w < px1
            or crop_y + target_h < py1):
        # 理论上不会发生；保险起见不输出不完整构图
        return _manual(artifact, "crop_does_not_contain_all",
                       "构图结果无法包含全部手部/甲面候选区域")

    ctx.check()
    cropped = image.crop((crop_x, crop_y, crop_x + target_w, crop_y + target_h))
    out = write_output(ctx, cropped, fmt="png", icc_profile=icc)
    confidences = [float(hand.get("confidence", 0.0)) for hand in hands]
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={
            "width": out.width,
            "height": out.height,
            "ratio": ratio_key,
            "padding": padding,
            "hands": len(hands),
            "min_confidence": min(confidences),
            "crop": {"x": crop_x, "y": crop_y, "width": target_w, "height": target_h},
            "bbox": {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0},
            "adapter": detected.get("adapter"),
        },
    )
