"""图片文字识别（OCR）跨平台 Provider（TAG-BR-003 / DEPLOY-BR-007）。

- macOS 原生：Apple Vision 框架（`VNRecognizeTextRequest`），离线、0.02–0.2 秒/张、中文准确；
- 其他平台（Docker/Linux）：RapidOCR（ONNX Runtime，PP-OCR 模型随包分发，CPU 可跑）；
- 都不可用：`backend="unavailable"`，调用方据此展示"本机未启用文字识别"，
  而不是假装"这张图没有文字"。

Provider 由 `NAIL_MEDIA_OCR_PROVIDER` 控制（`auto|vision|rapidocr|unavailable`），
默认 `auto`：darwin 优先 Vision、其次 RapidOCR；非 darwin 用 RapidOCR。
统一返回结构：`recognize` → `{"text", "lines", "backend"}`；
`text_boxes` → `[{"text", "confidence", "x", "y", "width", "height"}]` 或 `None`（不可用）。
"""
from __future__ import annotations

import importlib.util
import os
import sys
import threading

from nail_media.model.tag_schema import normalize_text

# 低于该置信度的候选行多半是噪点或花纹，直接丢弃
MIN_CONFIDENCE = 0.30
VISION = "vision"
RAPIDOCR = "rapidocr"
UNAVAILABLE = "unavailable"
TESSERACT = "tesseract"          # 历史 text_source 兼容值
# 可写入 text_source 的有效识别后端（保证旧数据仍可检索）
AVAILABLE_BACKENDS = (VISION, RAPIDOCR, TESSERACT)

_ENGINE = None
_ENGINE_FAILED = False
_ENGINE_LOCK = threading.Lock()


def _modules():
    """延迟导入 Apple Vision，避免在非 macOS 环境直接 ImportError。"""
    if sys.platform != "darwin":
        return None
    try:
        from Foundation import NSURL
        import Vision
        from Quartz import CGImageSourceCreateWithURL, CGImageSourceCreateImageAtIndex
    except ImportError:
        return None
    return NSURL, Vision, CGImageSourceCreateWithURL, CGImageSourceCreateImageAtIndex


def _rapidocr_module_available() -> bool:
    try:
        return importlib.util.find_spec("rapidocr_onnxruntime") is not None
    except (ImportError, ValueError):
        return False


def _rapidocr_engine():
    global _ENGINE, _ENGINE_FAILED
    if _ENGINE is not None:
        return _ENGINE
    if _ENGINE_FAILED:
        return None
    with _ENGINE_LOCK:
        if _ENGINE is None and not _ENGINE_FAILED:
            try:
                from rapidocr_onnxruntime import RapidOCR
                _ENGINE = RapidOCR()
            except Exception:  # noqa: BLE001 - 引擎/模型加载失败按不可用处理
                _ENGINE_FAILED = True
    return _ENGINE


def _provider_override() -> str:
    value = os.environ.get("NAIL_MEDIA_OCR_PROVIDER", "").strip().lower()
    return value if value in (VISION, RAPIDOCR, UNAVAILABLE) else ""


def provider() -> str:
    """当前生效的 OCR 后端：`vision` / `rapidocr` / `unavailable`。"""
    override = _provider_override()
    if override == UNAVAILABLE:
        return UNAVAILABLE
    if override == VISION:
        return VISION if _modules() is not None else UNAVAILABLE
    if override == RAPIDOCR:
        return RAPIDOCR if _rapidocr_engine() is not None else UNAVAILABLE
    if _modules() is not None:
        return VISION
    if _rapidocr_engine() is not None:
        return RAPIDOCR
    return UNAVAILABLE


def available() -> bool:
    return provider() != UNAVAILABLE


def _vision_boxes(path) -> list[dict] | None:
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
    request.setRecognitionLevel_(0)              # 0 = accurate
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


def _rapidocr_boxes(path) -> list[dict] | None:
    """RapidOCR 结果统一成与 Vision 相同的像素框结构（左上原点）。"""
    engine = _rapidocr_engine()
    if engine is None:
        return None
    try:
        result, _elapse = engine(str(path))
    except Exception:  # noqa: BLE001 - 单张读图失败按"无文字"处理，不影响打标
        return []
    boxes: list[dict] = []
    for item in result or []:
        try:
            points, raw_text, score = item[0], item[1], float(item[2])
        except (TypeError, ValueError, IndexError):
            continue
        text = str(raw_text or "").strip()
        if not text or score < MIN_CONFIDENCE:
            continue
        try:
            xs = [float(p[0]) for p in points]
            ys = [float(p[1]) for p in points]
        except (TypeError, ValueError, IndexError):
            continue
        x = max(0, int(round(min(xs))))
        y = max(0, int(round(min(ys))))
        box_w = max(1, int(round(max(xs) - min(xs))))
        box_h = max(1, int(round(max(ys) - min(ys))))
        boxes.append({"text": text, "confidence": score,
                      "x": x, "y": y, "width": box_w, "height": box_h})
    return boxes


def _boxes(path, selected: str) -> list[dict] | None:
    if selected == VISION:
        return _vision_boxes(path)
    if selected == RAPIDOCR:
        return _rapidocr_boxes(path)
    return None


def text_boxes(path) -> list[dict] | None:
    """返回 OCR 文本行及像素框（左上原点），用于水印检测；不可用时返回 None。"""
    selected = provider()
    if selected == UNAVAILABLE:
        return None
    return _boxes(path, selected)


def recognize(path) -> dict:
    """返回 {"text", "lines", "backend"}；无法识别时 backend=unavailable。"""
    selected = provider()
    if selected == UNAVAILABLE:
        return {"text": "", "lines": [], "backend": UNAVAILABLE}
    boxes = _boxes(path, selected)
    if boxes is None:
        return {"text": "", "lines": [], "backend": UNAVAILABLE}
    lines = [str(box["text"]).strip() for box in boxes if str(box.get("text") or "").strip()]
    # 去掉空行与完全重复的行（副标题常被重复识别）
    unique = list(dict.fromkeys(lines))
    return {"text": normalize_text(" ".join(unique)), "lines": unique, "backend": selected}
