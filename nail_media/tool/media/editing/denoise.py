"""denoise：OpenCV 受控强度降噪；缺依赖时明确不可用，不伪造结果。"""
from __future__ import annotations

from typing import Any, Mapping

from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import ToolContext, ToolFailure, load_image, write_output

try:  # 可选依赖：pyproject 的 editing extra
    import cv2

    HAS_CV2 = True
except ImportError:                                        # pragma: no cover - 由缺依赖用例覆盖
    cv2 = None
    HAS_CV2 = False

SPEC = ToolSpec(
    id="denoise",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {"strength": {"type": "integer", "minimum": 1, "maximum": 10}},
        "required": ["strength"],
    },
    resource_class="cpu",
    timeout_seconds=30,
)


def dependency_available() -> bool:
    return HAS_CV2


def available() -> tuple[bool, str | None]:
    if HAS_CV2:
        return True, None
    return False, "缺少依赖 opencv-python-headless（pip install '.[editing]'）"


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    if not HAS_CV2:                                        # pragma: no cover - 见上
        raise ToolFailure("MODEL_UNAVAILABLE", available()[1] or "缺少依赖")
    import numpy as np
    from PIL import Image

    ctx.check()
    image, icc = load_image(ctx.resolve(artifact.relative_path))
    strength = int(params["strength"])
    h_value = float(strength) * 2.0
    alpha = None
    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        alpha = rgba.getchannel("A")
        rgb = rgba.convert("RGB")
    else:
        rgb = image.convert("RGB")
    array = np.asarray(rgb, dtype="uint8")
    ctx.check()
    denoised = cv2.fastNlMeansDenoisingColored(array, None, h_value, h_value, 7, 21)
    result = Image.fromarray(denoised)
    if alpha is not None:
        result.putalpha(alpha)
    ctx.check()
    out = write_output(ctx, result, fmt="png", icc_profile=icc)
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={"strength": strength, "h": h_value, "template_window": 7, "search_window": 21},
    )
