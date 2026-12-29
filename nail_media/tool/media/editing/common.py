"""素材加工工具共用：受控上下文、解码（EXIF transpose）、原子写出。

约定（contracts/tools.md、docs/architecture.md）：
- 输入先做 EXIF transpose，后续坐标都基于"当前步骤图像"；
- 保留输入 ICC profile，不静默丢弃或改色域；
- 中间产物无损 PNG，最终格式由 display_export 决定；
- 写文件走同目录 .tmp → fsync → os.replace，失败不留半成品；
- 输出文件名 `<step_no>-<sha256>.<ext>`，位于 ctx.work_dir 内。
"""
from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from PIL import Image, ImageOps

from nail_media.model import editing_schema as schema
from nail_media.model.editing_schema import ImageArtifact, ToolResult

SAVE_FORMAT = {"webp": "WEBP", "png": "PNG", "jpeg": "JPEG"}


class ToolFailure(Exception):
    """工具内的受控失败：带契约错误码。"""

    def __init__(self, code: str, message: str):
        if code not in schema.ERROR_CODES:
            raise ValueError(f"未知错误码：{code}")
        self.code = code
        self.message = message
        super().__init__(message)

    def as_result(self) -> ToolResult:
        return ToolResult(status="FAILED", error_code=self.code, message=self.message)


@dataclass
class ToolContext:
    """执行一步所需的全部外部能力，均由调用方注入（无网络、无 shell、无任意路径）。"""

    root: Path
    work_dir: Path
    step_no: int = 0
    deadline: float | None = None                        # time.monotonic() 时刻
    cancel: Callable[[], bool] | None = None
    model_adapter: Any = None

    def resolve(self, relative_path: str) -> Path:
        """把相对路径解析到素材库根目录内；拒绝绝对路径、上级目录与 symlink。"""
        if not isinstance(relative_path, str) or not relative_path:
            raise ToolFailure("INVALID_PARAMS", "路径必须是非空相对路径")
        candidate = Path(relative_path)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ToolFailure("INVALID_PARAMS", f"路径必须位于素材库内：{relative_path}")
        root = self.root.resolve()
        path = (root / candidate)
        if path.is_symlink():
            raise ToolFailure("INVALID_PARAMS", f"不接受 symlink：{relative_path}")
        resolved = path.resolve()
        if not (resolved == root or path.is_relative_to(root)):
            raise ToolFailure("INVALID_PARAMS", f"路径逃出素材库：{relative_path}")
        return resolved

    def check(self) -> None:
        """取消 / 超时检查。"""
        if self.cancel is not None and self.cancel():
            raise ToolFailure("CANCELLED", "任务已取消")
        if self.deadline is not None:
            import time

            if time.monotonic() > self.deadline:
                raise ToolFailure("TIMEOUT", "步骤执行超出预算时间")


def load_image(path: Path) -> tuple[Image.Image, bytes | None]:
    """解码输入图片并按 EXIF 方向摆正；返回 (图像, ICC profile 或 None)。"""
    try:
        with Image.open(path) as raw:
            raw.load()
            icc = raw.info.get("icc_profile") or None
            oriented = ImageOps.exif_transpose(raw)
            oriented.load()
            image = oriented.copy()
    except ToolFailure:
        raise
    except Exception as error:  # noqa: BLE001 - 解码失败统一转为契约错误码
        raise ToolFailure("QUALITY_FAILED", f"图片无法解码：{type(error).__name__}") from error
    if image.width * image.height > schema.MAX_INPUT_PIXELS:
        raise ToolFailure(
            "INVALID_PARAMS",
            f"输入 {image.width}x{image.height} 超过 {schema.MAX_INPUT_PIXELS} 像素上限",
        )
    return image, icc


def image_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cleanup_tmp(work_dir: Path) -> None:
    """清理工作目录里的 .tmp 半成品。"""
    if not work_dir.is_dir():
        return
    for leftover in work_dir.glob(".tmp-*"):
        leftover.unlink(missing_ok=True)


def write_output(
    ctx: ToolContext,
    image: Image.Image,
    *,
    fmt: str,
    quality: int | None = None,
    icc_profile: bytes | None = None,
    step_no: int | None = None,
) -> ImageArtifact:
    """把图像写到 ctx.work_dir，返回带 sha256 的 artifact。"""
    if fmt not in SAVE_FORMAT:
        raise ToolFailure("INVALID_PARAMS", f"不支持的输出格式：{fmt}")
    width, height = image.width, image.height
    if max(width, height) > schema.MAX_OUTPUT_SIDE or width * height > schema.MAX_OUTPUT_PIXELS:
        raise ToolFailure(
            "INVALID_PARAMS",
            f"输出 {width}x{height} 超出 {schema.MAX_OUTPUT_SIDE} 边长 / "
            f"{schema.MAX_OUTPUT_PIXELS} 像素上限",
        )
    root = ctx.root.resolve()
    # ctx.work_dir 相对路径时按素材库根解析（不是相对 cwd），避免双层前缀
    work_dir = ctx.work_dir if ctx.work_dir.is_absolute() else root / ctx.work_dir
    work_dir = work_dir.resolve()
    if not work_dir.is_relative_to(root):
        raise ToolFailure("INVALID_PARAMS", "工作目录必须位于素材库内")
    work_dir.mkdir(parents=True, exist_ok=True)

    ext = schema.EXT_BY_FORMAT[fmt]
    tmp = work_dir / f".tmp-{uuid.uuid4().hex}.{ext}"
    save_kwargs: dict[str, Any] = {}
    if quality is not None and fmt in ("webp", "jpeg"):
        save_kwargs["quality"] = int(quality)
    if fmt == "webp":
        save_kwargs["method"] = 4
    if icc_profile:
        save_kwargs["icc_profile"] = icc_profile
    try:
        image.save(tmp, format=SAVE_FORMAT[fmt], **save_kwargs)
        with open(tmp, "rb") as handle:
            os.fsync(handle.fileno())
        sha = image_sha(tmp)
        index = ctx.step_no if step_no is None else step_no
        final = work_dir / f"{index}-{sha}.{ext}"
        if final.exists():
            tmp.unlink(missing_ok=True)
        else:
            os.replace(tmp, final)
    except ToolFailure:
        tmp.unlink(missing_ok=True)
        raise
    except OSError as error:
        tmp.unlink(missing_ok=True)
        raise ToolFailure("IO_ERROR", f"写出失败：{error}") from error
    return ImageArtifact(
        relative_path=final.relative_to(root).as_posix(),
        sha256=sha,
        width=width,
        height=height,
        mime=schema.MIME_BY_FORMAT[fmt],
    )


def noop_result(artifact: ImageArtifact, *, reason: str, metrics: Mapping[str, Any]) -> ToolResult:
    payload: dict[str, Any] = {"noop": True, "reason": reason}
    payload.update(metrics)
    return ToolResult(
        status="SKIPPED",
        artifact=artifact,
        metrics=payload,
        warnings=(reason,),
    )
