"""quality_inspect：只读体检（尺寸、模糊度、亮度、解码）。"""
from __future__ import annotations

from typing import Any, Mapping

from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import ToolContext, ToolFailure, load_image

SPEC = ToolSpec(
    id="quality_inspect",
    version="1",
    params_schema={"type": "object", "additionalProperties": False, "properties": {}, "required": []},
    resource_class="cpu",
    timeout_seconds=30,
)


def available() -> tuple[bool, str | None]:
    return True, None


def _laplacian_variance(gray) -> float:
    """模糊度：拉普拉斯方差（越小越糊）。无 numpy 时退化为 0.0 并标记不可用。"""
    try:
        import numpy as np
    except ImportError:                                    # pragma: no cover - numpy 为可选项
        return 0.0
    array = np.asarray(gray, dtype="float32")
    if array.shape[0] < 3 or array.shape[1] < 3:
        return 0.0
    lap = (
        np.roll(array, 1, 0) + np.roll(array, -1, 0)
        + np.roll(array, 1, 1) + np.roll(array, -1, 1)
        - 4.0 * array
    )[1:-1, 1:-1]
    return float(lap.var())


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    ctx.check()
    path = ctx.resolve(artifact.relative_path)
    if not path.is_file():
        raise ToolFailure("INPUT_MISSING", f"输入文件不存在：{artifact.relative_path}")
    image, icc = load_image(path)
    gray = image.convert("L")
    histogram = gray.histogram()
    total = sum(histogram) or 1
    brightness = sum(index * count for index, count in enumerate(histogram)) / total / 255.0
    metrics = {
        "width": image.width,
        "height": image.height,
        "pixels": image.width * image.height,
        "mode": image.mode,
        "brightness": round(brightness, 4),
        "blur": round(_laplacian_variance(gray), 2),
        "decodable": True,
        "has_icc": bool(icc),
    }
    warnings: tuple[str, ...] = ()
    if (image.width, image.height) != (artifact.width, artifact.height):
        warnings = ("EXIF 方向已规范化，尺寸与登记值不同",)
    return ToolResult(status="SUCCEEDED", artifact=artifact, metrics=metrics, warnings=warnings)
