"""人脸检测适配器（TAG-BR-006 / COS-BR-006）。

用 macOS 自带的 Vision 框架（`VNDetectFaceRectanglesRequest`）：离线、几十毫秒/张、
不依赖外部模型与网络。非 macOS 或缺少 pyobjc 时返回 `backend="unavailable"`，
调用方保持已有 `has_face` 值或人工标记，不静默假设无人脸。
"""
from __future__ import annotations

import sys

BACKEND = "vision"
UNAVAILABLE = "unavailable"
MIN_CONFIDENCE = 0.50


def _modules():
    if sys.platform != "darwin":
        return None
    try:
        from Foundation import NSURL
        import Vision
        from Quartz import CGImageSourceCreateWithURL, CGImageSourceCreateImageAtIndex
    except ImportError:
        return None
    if not hasattr(Vision, "VNDetectFaceRectanglesRequest"):
        return None
    return NSURL, Vision, CGImageSourceCreateWithURL, CGImageSourceCreateImageAtIndex


def available() -> bool:
    return _modules() is not None


def detect(path) -> dict:
    """返回 {"has_face": bool, "faces": int, "backend": "vision"|"unavailable"}。"""
    modules = _modules()
    if modules is None:
        return {"has_face": False, "faces": 0, "backend": UNAVAILABLE}
    NSURL, Vision, source_with_url, image_at_index = modules
    try:
        url = NSURL.fileURLWithPath_(str(path))
        source = source_with_url(url, None)
        if source is None:
            return {"has_face": False, "faces": 0, "backend": UNAVAILABLE}
        image = image_at_index(source, 0, None)
        if image is None:
            return {"has_face": False, "faces": 0, "backend": UNAVAILABLE}
        request = Vision.VNDetectFaceRectanglesRequest.alloc().init()
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, {})
        ok, _error = handler.performRequests_error_([request], None)
        if not ok:
            return {"has_face": False, "faces": 0, "backend": UNAVAILABLE}
        faces = 0
        for observation in request.results() or []:
            try:
                confidence = float(observation.confidence())
            except Exception:  # noqa: BLE001 - 无置信度字段时按已检出处理
                confidence = 1.0
            if confidence >= MIN_CONFIDENCE:
                faces += 1
    except Exception:  # noqa: BLE001 - 系统框架异常按不可用处理，不误判无人脸
        return {"has_face": False, "faces": 0, "backend": UNAVAILABLE}
    return {"has_face": faces > 0, "faces": faces, "backend": BACKEND}
