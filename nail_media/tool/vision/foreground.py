"""主体（手/美甲）前景遮罩适配器（EDIT1-BR-011）。

使用 macOS 14+ 自带的 Vision 前景实例遮罩（VNGenerateForegroundInstanceMaskRequest）：
离线、无需下载模型与权重。非 macOS 或系统 API 缺失时明确不可用，不静默降级成别的算法。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

FLOAT32_FORMAT = 1278226534          # kCVPixelFormatType_OneComponent32Float
UINT8_FORMAT = 1278226488            # kCVPixelFormatType_OneComponent8
UNAVAILABLE_REASON = "本机不支持主体分割（需 macOS 14+ 的 Vision 前景遮罩），无法做背景虚化"


def _modules():
    if sys.platform != "darwin":
        return None
    try:
        from Foundation import NSURL
        import Quartz
        import Vision
        from Quartz import CGImageSourceCreateImageAtIndex, CGImageSourceCreateWithURL
    except ImportError:
        return None
    if not hasattr(Vision, "VNGenerateForegroundInstanceMaskRequest"):
        return None
    return NSURL, Vision, Quartz, CGImageSourceCreateWithURL, CGImageSourceCreateImageAtIndex


def available() -> tuple[bool, str | None]:
    if _modules() is not None:
        return True, None
    return False, UNAVAILABLE_REASON


def _resize_mask(mask: np.ndarray, width: int, height: int) -> np.ndarray:
    if mask.shape == (height, width):
        return mask
    try:
        import cv2

        return cv2.resize(mask, (width, height), interpolation=cv2.INTER_LINEAR)
    except ImportError:                                    # pragma: no cover - 缺 cv2 时用 PIL
        from PIL import Image

        resized = Image.fromarray(mask, mode="F").resize((width, height), Image.BILINEAR)
        return np.asarray(resized, dtype=np.float32)


def subject_mask(path: str | Path) -> np.ndarray | None:
    """返回与原图同尺寸的 float32 主体遮罩（1=主体，0=背景）；无主体/不可用时返回 None。"""
    modules = _modules()
    if modules is None:
        return None
    NSURL, Vision, Quartz, source_with_url, image_at_index = modules
    try:
        url = NSURL.fileURLWithPath_(str(path))
        source = source_with_url(url, None)
        if source is None:
            return None
        cg_image = image_at_index(source, 0, None)
        if cg_image is None:
            return None
        width = int(Quartz.CGImageGetWidth(cg_image))
        height = int(Quartz.CGImageGetHeight(cg_image))
        if not width or not height:
            return None
        request = Vision.VNGenerateForegroundInstanceMaskRequest.alloc().init()
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg_image, {})
        ok, _error = handler.performRequests_error_([request], None)
        results = request.results() or []
        if not ok or not results:
            return None
        observation = results[0]
        if not observation.allInstances():
            return None
        buffer = observation.createMaskForInstances_error_(observation.allInstances(), None)
        if buffer is None:
            return None
        pixel_format = Quartz.CVPixelBufferGetPixelFormatType(buffer)
        if pixel_format == FLOAT32_FORMAT:
            dtype = np.float32
            scale = 1.0
        elif pixel_format == UINT8_FORMAT:
            dtype = np.uint8
            scale = 255.0
        else:                                              # pragma: no cover - 未知格式不猜
            return None
        mask_w = int(Quartz.CVPixelBufferGetWidth(buffer))
        mask_h = int(Quartz.CVPixelBufferGetHeight(buffer))
        row_bytes = int(Quartz.CVPixelBufferGetBytesPerRow(buffer))
        Quartz.CVPixelBufferLockBaseAddress(buffer, 1)
        try:
            base = Quartz.CVPixelBufferGetBaseAddress(buffer)
            if base is None:
                return None
            itemsize = np.dtype(dtype).itemsize
            raw = np.frombuffer(base.as_buffer(row_bytes * mask_h), dtype=dtype)
            raw = raw.reshape(mask_h, row_bytes // itemsize)[:, :mask_w]
            mask = raw.astype(np.float32) / scale
        finally:
            Quartz.CVPixelBufferUnlockBaseAddress(buffer, 1)
    except Exception:                                      # noqa: BLE001 - 系统框架异常按无主体处理
        return None
    mask = np.clip(mask, 0.0, 1.0)
    return _resize_mask(mask, width, height).astype(np.float32)
