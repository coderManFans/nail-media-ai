"""display_export：唯一允许的最终步骤，产出 WebP/PNG/JPEG 展示图。"""
from __future__ import annotations

from typing import Any, Mapping

from PIL import Image

from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import ToolContext, ToolFailure, load_image, write_output
from nail_media.tool.media.editing.resize import target_size

SPEC = ToolSpec(
    id="display_export",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "format": {"enum": ["webp", "png", "jpeg"]},
            "quality": {"type": "integer", "minimum": 60, "maximum": 100},
            "max_side": {"type": "integer", "minimum": 128, "maximum": 4096},
        },
        "required": ["format", "quality", "max_side"],
    },
    resource_class="cpu",
    timeout_seconds=30,
)


def available() -> tuple[bool, str | None]:
    return True, None


def _has_alpha(image: Image.Image) -> bool:
    if image.mode in ("RGBA", "LA"):
        return True
    return image.mode == "P" and "transparency" in image.info


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    ctx.check()
    image, icc = load_image(ctx.resolve(artifact.relative_path))
    fmt = str(params["format"])
    quality = int(params["quality"])
    max_side = int(params["max_side"])

    if fmt == "jpeg" and _has_alpha(image):
        raise ToolFailure(
            "INVALID_PARAMS",
            "透明图转 JPEG 需要明确背景色；当前 recipe schema 不允许 background 参数，拒绝静默填白",
        )

    width, height = target_size(image.width, image.height, max_side)
    if (width, height) != (image.width, image.height):
        ctx.check()
        image = image.resize((width, height), Image.LANCZOS)
    if fmt == "jpeg":
        image = image.convert("RGB")
    elif fmt in ("webp", "png") and image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA" if _has_alpha(image) else "RGB")

    ctx.check()
    out = write_output(ctx, image, fmt=fmt, quality=quality, icc_profile=icc)
    size_bytes = ctx.resolve(out.relative_path).stat().st_size
    return ToolResult(
        status="SUCCEEDED",
        artifact=out,
        metrics={
            "format": fmt,
            "quality": quality if fmt != "png" else None,
            "max_side": max_side,
            "width": out.width,
            "height": out.height,
            "bytes": size_bytes,
        },
    )
