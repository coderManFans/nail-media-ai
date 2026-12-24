"""crop：矩形必须完整位于当前步骤图像内。"""
from __future__ import annotations

from typing import Any, Mapping

from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import ToolContext, ToolFailure, load_image, write_output

SPEC = ToolSpec(
    id="crop",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "x": {"type": "integer", "minimum": 0},
            "y": {"type": "integer", "minimum": 0},
            "width": {"type": "integer", "minimum": 1},
            "height": {"type": "integer", "minimum": 1},
        },
        "required": ["x", "y", "width", "height"],
    },
    resource_class="cpu",
    timeout_seconds=30,
)


def available() -> tuple[bool, str | None]:
    return True, None


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    ctx.check()
    image, icc = load_image(ctx.resolve(artifact.relative_path))
    x, y, width, height = (int(params[key]) for key in ("x", "y", "width", "height"))
    if x + width > image.width or y + height > image.height:
        raise ToolFailure(
            "INVALID_PARAMS",
            f"裁剪矩形 {x},{y} {width}x{height} 超出图像范围 {image.width}x{image.height}",
        )
    ctx.check()
    cropped = image.crop((x, y, x + width, y + height))
    out = write_output(ctx, cropped, fmt="png", icc_profile=icc)
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={"rect": [x, y, width, height], "width": out.width, "height": out.height},
    )
