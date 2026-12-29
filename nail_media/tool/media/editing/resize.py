"""resize：等比缩放且不放大。"""
from __future__ import annotations

from typing import Any, Mapping

from PIL import Image

from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import (
    ToolContext,
    load_image,
    noop_result,
    write_output,
)

SPEC = ToolSpec(
    id="resize",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {"max_side": {"type": "integer", "minimum": 128, "maximum": 4096}},
        "required": ["max_side"],
    },
    resource_class="cpu",
    timeout_seconds=30,
)


def available() -> tuple[bool, str | None]:
    return True, None


def target_size(width: int, height: int, max_side: int) -> tuple[int, int]:
    longest = max(width, height)
    if longest <= max_side:
        return width, height
    scale = max_side / longest
    return max(1, round(width * scale)), max(1, round(height * scale))


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    ctx.check()
    image, icc = load_image(ctx.resolve(artifact.relative_path))
    max_side = int(params["max_side"])
    width, height = target_size(image.width, image.height, max_side)
    if (width, height) == (image.width, image.height):
        return noop_result(artifact, reason="无需缩小（不放大）", metrics={"max_side": max_side})
    ctx.check()
    resized = image.resize((width, height), Image.LANCZOS)
    out = write_output(ctx, resized, fmt="png", icc_profile=icc)
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={"max_side": max_side, "width": out.width, "height": out.height},
    )
