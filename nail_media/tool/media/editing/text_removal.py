"""text_removal：去除图片上的文字（文案/教程字幕等）（EDIT1-BR-012）。

与 watermark_removal 的区别：去水印自动模式为保守策略（只删平台/账号水印关键词，避免误删字幕）；
本工具面向"整张图上的文字都要去掉"：auto 模式删除 OCR 识别到的全部文字框（可按 min_confidence 过滤），
region 模式按手动像素矩形修复。未识别到文字 → SKIPPED；区域过大/越界 → INVALID_PARAMS；
本机没有文字识别能力时 auto 明确 MODEL_UNAVAILABLE，不伪造成功；输出无损 PNG，保留 alpha/ICC。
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
from nail_media.tool.vision import ocr

try:  # 可选依赖：pyproject 的 editing extra
    import cv2

    HAS_CV2 = True
except ImportError:                                        # pragma: no cover
    cv2 = None
    HAS_CV2 = False

SPEC = ToolSpec(
    id="text_removal",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "mode": {"type": "string", "enum": ["auto", "region"]},
            "x": {"type": "integer", "minimum": 0, "maximum": 8192},
            "y": {"type": "integer", "minimum": 0, "maximum": 8192},
            "width": {"type": "integer", "minimum": 8, "maximum": 8192},
            "height": {"type": "integer", "minimum": 8, "maximum": 8192},
            "padding": {"type": "integer", "minimum": 0, "maximum": 64},
            "radius": {"type": "integer", "minimum": 1, "maximum": 15},
            "min_confidence": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "required": [],
    },
    resource_class="cpu",
    timeout_seconds=60,
)

MAX_AREA_RATIO = 0.60
DEFAULT_MIN_CONFIDENCE = 0.3


def text_boxes(path):                                      # 测试可注入/替换
    return ocr.text_boxes(path)


def dependency_available() -> bool:
    return HAS_CV2


def available() -> tuple[bool, str | None]:
    if HAS_CV2:
        return True, None
    return False, "缺少依赖 opencv-python-headless（pip install '.[editing]'）"


def _clamp_box(box: Mapping[str, Any], width: int, height: int, padding: int) -> tuple[int, int, int, int]:
    x1 = max(0, int(box["x"]) - padding)
    y1 = max(0, int(box["y"]) - padding)
    x2 = min(width, int(box["x"]) + int(box["width"]) + padding)
    y2 = min(height, int(box["y"]) + int(box["height"]) + padding)
    return x1, y1, max(0, x2 - x1), max(0, y2 - y1)


def _region_boxes(params: Mapping[str, Any], width: int, height: int) -> list[dict[str, int]]:
    for key in ("x", "y", "width", "height"):
        if key not in params:
            raise ToolFailure("INVALID_PARAMS", "手动区域模式需要同时提供 x、y、width、height")
    x, y = int(params["x"]), int(params["y"])
    w, h = int(params["width"]), int(params["height"])
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
        raise ToolFailure(
            "INVALID_PARAMS",
            f"修复区域 ({x},{y},{w},{h}) 超出图片范围 {width}x{height}",
        )
    if (w * h) / float(width * height) > MAX_AREA_RATIO:
        raise ToolFailure("INVALID_PARAMS", "修复区域超过画面 60%，请缩小范围或改用裁剪")
    return [{"x": x, "y": y, "width": w, "height": h}]


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    if not HAS_CV2:                                        # pragma: no cover
        raise ToolFailure("MODEL_UNAVAILABLE", available()[1] or "缺少依赖")
    import numpy as np

    ctx.check()
    path = ctx.resolve(artifact.relative_path)
    image, icc = load_image(path)
    width, height = image.size
    mode = str(params.get("mode") or "auto")
    padding = int(params.get("padding", 8))
    radius = int(params.get("radius", 4))
    min_confidence = float(params.get("min_confidence", DEFAULT_MIN_CONFIDENCE))

    if mode == "region":
        boxes = _region_boxes(params, width, height)
        text_lines = 0
    else:
        raw_boxes = text_boxes(path)
        if raw_boxes is None:
            raise ToolFailure(
                "MODEL_UNAVAILABLE",
                "本机未启用文字识别（macOS Vision），无法自动检测文字；请把检测方式改为手动区域",
            )
        text_lines = len(raw_boxes)
        boxes = [dict(box) for box in raw_boxes
                 if float(box.get("confidence", 0.0)) >= min_confidence]
        if not boxes:
            return noop_result(artifact, reason="未检测到可去除的文字，已跳过",
                               metrics={"mode": mode, "boxes_removed": 0, "text_lines": text_lines,
                                        "min_confidence": min_confidence, "noop": True})
    clamped = [_clamp_box(box, width, height, padding) for box in boxes]
    clamped = [box for box in clamped if box[2] > 0 and box[3] > 0]
    mask_area = sum(w * h for _, _, w, h in clamped)
    if mask_area / float(width * height) > MAX_AREA_RATIO:
        raise ToolFailure("INVALID_PARAMS", "检测到的文字区域超过画面 60%，已拒绝修复；请改用裁剪")

    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        alpha = rgba.getchannel("A")
        rgb = rgba.convert("RGB")
    else:
        alpha = None
        rgb = image.convert("RGB")
    array = np.asarray(rgb, dtype="uint8")
    mask = np.zeros((height, width), dtype="uint8")
    for x1, y1, w, h in clamped:
        mask[y1:y1 + h, x1:x1 + w] = 255
    ctx.check()
    kernel = np.ones((3, 3), dtype="uint8")
    mask = cv2.dilate(mask, kernel, iterations=1)
    bgr = cv2.cvtColor(array, cv2.COLOR_RGB2BGR)
    repaired = cv2.inpaint(bgr, mask, radius, cv2.INPAINT_TELEA)
    fixed = cv2.cvtColor(repaired, cv2.COLOR_BGR2RGB)
    result = Image.fromarray(fixed, "RGB")
    if alpha is not None:
        result.putalpha(alpha)
    ctx.check()
    out = write_output(ctx, result, fmt="png", icc_profile=icc)
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={
            "mode": mode,
            "boxes_removed": len(clamped),
            "text_lines": text_lines,
            "min_confidence": min_confidence,
            "padding": padding,
            "radius": radius,
            "method": "telea",
            "area_ratio": round(mask_area / float(width * height), 4),
        },
    )
