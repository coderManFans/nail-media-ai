"""图片文字识别（OCR）。

用 macOS 自带的 Vision 框架（`VNRecognizeTextRequest`）：离线、0.02–0.2 秒/张、中文识别准确，
而且**不会幻觉**——这比让视觉大模型"顺便抄字"可靠得多（实测同一个 7B 模型对教程字幕的
漏抄率约 40%，而 Vision 把这些字都读出来了）。

非 macOS 或缺少 pyobjc 时返回 `backend="unavailable"`，调用方据此展示"本机未启用文字识别"，
而不是假装"这张图没有文字"。
"""
from __future__ import annotations

import sys

from nail_media.model.tag_schema import normalize_text

# 低于该置信度的候选行多半是噪点或花纹，直接丢弃
MIN_CONFIDENCE = 0.30
BACKEND = "vision"
UNAVAILABLE = "unavailable"


def _modules():
    """延迟导入，避免在非 macOS 环境直接 ImportError。"""
    if sys.platform != "darwin":
        return None
    try:
        from Foundation import NSURL
        import Vision
        from Quartz import CGImageSourceCreateWithURL, CGImageSourceCreateImageAtIndex
    except ImportError:
        return None
    return NSURL, Vision, CGImageSourceCreateWithURL, CGImageSourceCreateImageAtIndex


def available() -> bool:
    return _modules() is not None


def _recognize_lines(path):
    modules = _modules()
    if modules is None:
        return None
    NSURL, Vision, source_with_url, image_at_index = modules
    url = NSURL.fileURLWithPath_(str(path))
    source = source_with_url(url, None)
    if source is None:
        return []
    image = image_at_index(source, 0, None)
    if image is None:
        return []
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(0)              # 0 = accurate
    request.setRecognitionLanguages_(["zh-Hans", "en-US"])
    request.setUsesLanguageCorrection_(True)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, {})
    handler.performRequests_error_([request], None)
    lines = []
    for observation in request.results() or []:
        candidates = observation.topCandidates_(1)
        if len(candidates) and float(candidates[0].confidence()) >= MIN_CONFIDENCE:
            lines.append(str(candidates[0].string()))
    return lines


def text_boxes(path) -> list[dict] | None:
    """返回 OCR 文本行及像素框（左上原点），用于水印检测；不可用时返回 None。"""
    modules = _modules()
    if modules is None:
        return None
    NSURL, Vision, source_with_url, image_at_index = modules
    from Quartz import CGImageGetHeight, CGImageGetWidth

    url = NSURL.fileURLWithPath_(str(path))
    source = source_with_url(url, None)
    if source is None:
        return []
    image = image_at_index(source, 0, None)
    if image is None:
        return []
    width, height = CGImageGetWidth(image), CGImageGetHeight(image)
    if not width or not height:
        return []
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(0)
    request.setRecognitionLanguages_(["zh-Hans", "en-US"])
    request.setUsesLanguageCorrection_(True)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, {})
    handler.performRequests_error_([request], None)
    boxes: list[dict] = []
    for observation in request.results() or []:
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        text = str(candidates[0].string()).strip()
        confidence = float(candidates[0].confidence())
        if not text or confidence < MIN_CONFIDENCE:
            continue
        rect = observation.boundingBox()
        x = max(0, min(width - 1, int(round(rect.origin.x * width))))
        # Vision 原点在左下角，转换为左上原点
        y = max(0, min(height - 1, int(round((1.0 - rect.origin.y - rect.size.height) * height))))
        box_w = max(1, min(width - x, int(round(rect.size.width * width))))
        box_h = max(1, min(height - y, int(round(rect.size.height * height))))
        boxes.append({"text": text, "confidence": confidence,
                      "x": x, "y": y, "width": box_w, "height": box_h})
    return boxes


def recognize(path) -> dict:
    """返回 {"text", "lines", "backend"}；无法识别时 backend=unavailable。"""
    lines = _recognize_lines(path)
    if lines is None:
        return {"text": "", "lines": [], "backend": UNAVAILABLE}
    # 去掉空行与完全重复的行（副标题常被重复识别）
    cleaned = [line.strip() for line in lines if line and line.strip()]
    unique = list(dict.fromkeys(cleaned))
    return {"text": normalize_text(" ".join(unique)), "lines": unique, "backend": BACKEND}