"""watermark_removal：文字水印检测 + OpenCV Telea 修复（EDIT1-BR-010）。

auto 模式用本机 Vision OCR 找出文字框，只修复匹配水印关键词或位于画面顶/底边缘的短文本行；
region 模式修复用户给定的像素矩形。未检测到水印 → SKIPPED；区域过大/越界 → INVALID_PARAMS；
本机没有文字识别能力时 auto 明确返回 MODEL_UNAVAILABLE，不伪造成功。
修复只作用于水印/文字框内，其余像素必须保持不变；中间产物无损 PNG，原图不改。
"""
from __future__ import annotations

import re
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

try:  # 可选依赖：pyproject 的 editing extra
    import cv2

    HAS_CV2 = True
except ImportError:                                        # pragma: no cover
    cv2 = None
    HAS_CV2 = False

from nail_media.tool.vision import ocr

SPEC = ToolSpec(
    id="watermark_removal",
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
        },
        "required": [],
    },
    resource_class="cpu",
    timeout_seconds=60,
)

WATERMARK_PATTERN = re.compile(
    r"(小红书|抖音|快手|微博|视频号|淘宝|天猫|水印|公众号|@|xiaohongshu|douyin|video\s*id)",
    re.IGNORECASE,
)
MAX_AREA_RATIO = 0.60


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


def _is_watermark_text(box: Mapping[str, Any], width: int, height: int) -> bool:
    """自动模式只移除明确的平台/账号水印文字。

    实测真实素材里 45/80 张带教程字幕或 OCR 碎片，仅凭"边角短文字"几何规则会误删字幕，
    因此自动模式只认关键词（平台名、@、水印等）；识别不到的水印/图标用 region 模式手动指定。
    """
    text = str(box.get("text") or "").strip()
    if not text:
        return False
    return bool(WATERMARK_PATTERN.search(text))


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

    if mode == "region":
        boxes = _region_boxes(params, width, height)
        text_lines = 0
    else:
        raw_boxes = text_boxes(path)
        if raw_boxes is None:
            raise ToolFailure(
                "MODEL_UNAVAILABLE",
                "本机未启用文字识别（macOS Vision），无法自动检测水印；请把检测方式改为手动区域",
            )
        text_lines = len(raw_boxes)
        boxes = [dict(box) for box in raw_boxes if _is_watermark_text(box, width, height)]
        if not boxes:
            return noop_result(artifact, reason="未检测到文字水印，已跳过",
                               metrics={"mode": mode, "boxes_removed": 0, "text_lines": text_lines})
    clamped = [_clamp_box(box, width, height, padding) for box in boxes]
    clamped = [box for box in clamped if box[2] > 0 and box[3] > 0]
    mask_area = sum(w * h for _, _, w, h in clamped)
    if mask_area / float(width * height) > MAX_AREA_RATIO:
        raise ToolFailure("INVALID_PARAMS", "检测到的水印区域超过画面 60%，已拒绝修复；请改用手动区域或裁剪")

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
    # 轻微膨胀覆盖文字抗锯齿边缘，再按半径修复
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
            "padding": padding,
            "radius": radius,
            "method": "telea",
            "area_ratio": round(mask_area / float(width * height), 4),
        },
    )
