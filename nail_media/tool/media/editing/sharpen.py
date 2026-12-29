"""sharpen：unsharp mask；amount=0 为无操作。"""
from __future__ import annotations

from typing import Any, Mapping

from PIL import ImageFilter

from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import (
    ToolContext,
    load_image,
    noop_result,
    write_output,
)

SPEC = ToolSpec(
    id="sharpen",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {"amount": {"type": "number", "minimum": 0, "maximum": 2}},
        "required": ["amount"],
    },
    resource_class="cpu",
    timeout_seconds=30,
)


def available() -> tuple[bool, str | None]:
    return True, None


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    ctx.check()
    amount = float(params["amount"])
    if amount == 0:
        return noop_result(artifact, reason="amount=0，未做锐化", metrics={"amount": 0.0})
    image, icc = load_image(ctx.resolve(artifact.relative_path))
    ctx.check()
    percent = int(round(amount * 120))
    sharpened = image.filter(ImageFilter.UnsharpMask(radius=2, percent=percent, threshold=2))
    out = write_output(ctx, sharpened, fmt="png", icc_profile=icc)
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={"amount": amount, "percent": percent, "radius": 2, "threshold": 2},
    )
