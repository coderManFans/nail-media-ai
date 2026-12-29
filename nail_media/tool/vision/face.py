"""人脸检测跨平台 Provider（TAG-BR-006 / TAG-BR-008 / COS-BR-006）。

- macOS 原生：Apple Vision 框架（`VNDetectFaceRectanglesRequest`），离线、几十毫秒/张；
- 其他平台（Docker/Linux）：OpenCV YuNet（轻量 ONNX 人脸检测器，权重按 `models.lock.json`
  声明的 sha256 校验，缺失或校验不符按不可用处理，绝不运行时下载）；
- 都不可用：`backend="unavailable"`，调用方保持已有 `has_face` 并进入人工复核，
  不静默假设无人脸。

Provider 由 `NAIL_MEDIA_FACE_PROVIDER` 控制（`auto|vision|opencv_yunet|unavailable`），
默认 `auto`：darwin 优先 Vision、其次 OpenCV YuNet；非 darwin 用 OpenCV YuNet。
统一返回结构：`{"has_face": bool, "faces": int, "backend": "vision"|"opencv_yunet"|"unavailable"}`。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

VISION = "vision"
OPENCV_YUNET = "opencv_yunet"
UNAVAILABLE = "unavailable"
MIN_CONFIDENCE = 0.50            # Apple Vision 置信度阈值
# OpenCV YuNet 在 1080×1920 图上把人脸缩到超出训练范围（10–300px）→ 先缩到长边 640 再推理；
# 阈值 0.75 是真实素材标定结果（16 张宿主标记含脸中 13 张真实人脸全部命中，120 张无脸样本 0 误报）。
YUNET_MIN_CONFIDENCE = 0.75
YUNET_MAX_SIDE = 640

# OpenCV Zoo YuNet（MIT，232KB，固定输入形状，适配 OpenCV 4.x）；sha256 以 locks 为准
YUNET_ID = "face_detection_yunet_2023mar"
YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"
PROJECT_ROOT = Path(__file__).resolve().parents[3]
VISION_LOCK_PATH = PROJECT_ROOT / "models.vision.lock.json"
YUNET_DEFAULT_PATH = PROJECT_ROOT / "models" / "vision" / YUNET_FILENAME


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


def model_path() -> Path:
    override = os.environ.get("NAIL_MEDIA_FACE_MODEL_PATH", "").strip()
    return Path(override).expanduser() if override else YUNET_DEFAULT_PATH


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def lock_entry(model_id: str = YUNET_ID) -> dict | None:
    """读取跨平台视觉权重锁（models.vision.lock.json）中的条目。"""
    try:
        data = json.loads(VISION_LOCK_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for item in data.get("models") or []:
        if isinstance(item, dict) and item.get("id") == model_id:
            return item
    return None


def _yunet_model() -> Path | None:
    """只接受 models.vision.lock.json 声明的权重（sha256 校验），不自动下载。"""
    entry = lock_entry()
    if not entry or not entry.get("sha256"):
        return None
    path = model_path()
    if not path.is_file():
        return None
    try:
        if _sha256(path) != entry["sha256"]:
            return None
    except OSError:
        return None
    return path


def _cv2_available() -> bool:
    try:
        return importlib.util.find_spec("cv2") is not None
    except (ImportError, ValueError):
        return False


def _yunet_available() -> bool:
    return _cv2_available() and _yunet_model() is not None


def _provider_override() -> str:
    value = os.environ.get("NAIL_MEDIA_FACE_PROVIDER", "").strip().lower()
    return value if value in (VISION, OPENCV_YUNET, UNAVAILABLE) else ""


def provider() -> str:
    """当前生效的人脸检测后端：`vision` / `opencv_yunet` / `unavailable`。"""
    override = _provider_override()
    if override == UNAVAILABLE:
        return UNAVAILABLE
    if override == VISION:
        return VISION if _modules() is not None else UNAVAILABLE
    if override == OPENCV_YUNET:
        return OPENCV_YUNET if _yunet_available() else UNAVAILABLE
    if _modules() is not None:
        return VISION
    if _yunet_available():
        return OPENCV_YUNET
    return UNAVAILABLE


def available() -> bool:
    return provider() != UNAVAILABLE


def _detect_vision(path) -> int | None:
    modules = _modules()
    if modules is None:
        return None
    NSURL, Vision, source_with_url, image_at_index = modules
    try:
        url = NSURL.fileURLWithPath_(str(path))
        source = source_with_url(url, None)
        if source is None:
            return None
        image = image_at_index(source, 0, None)
        if image is None:
            return None
        request = Vision.VNDetectFaceRectanglesRequest.alloc().init()
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, {})
        ok, _error = handler.performRequests_error_([request], None)
        if not ok:
            return None
        faces = 0
        for observation in request.results() or []:
            try:
                confidence = float(observation.confidence())
            except Exception:  # noqa: BLE001 - 无置信度字段时按已检出处理
                confidence = 1.0
            if confidence >= MIN_CONFIDENCE:
                faces += 1
        return faces
    except Exception:  # noqa: BLE001 - 系统框架异常按不可用处理，不误判无人脸
        return None


def _detect_yunet(path) -> int | None:
    model = _yunet_model()
    if model is None or not _cv2_available():
        return None
    try:
        import cv2
    except Exception:  # noqa: BLE001
        return None
    try:
        image = cv2.imread(str(path))
        if image is None:
            return None
        height, width = image.shape[:2]
        longest = max(height, width)
        if longest > YUNET_MAX_SIDE:
            scale = YUNET_MAX_SIDE / float(longest)
            image = cv2.resize(image, (max(1, int(width * scale)), max(1, int(height * scale))),
                               interpolation=cv2.INTER_AREA)
            height, width = image.shape[:2]
        detector = cv2.FaceDetectorYN_create(
            str(model), "", (width, height), YUNET_MIN_CONFIDENCE, 0.3, 5000)
        _retval, faces = detector.detect(image)
        if faces is None:
            return 0
        count = 0
        for row in faces:
            try:
                score = float(row[-1])
            except (TypeError, ValueError, IndexError):
                score = 1.0
            if score >= YUNET_MIN_CONFIDENCE:
                count += 1
        return count
    except Exception:  # noqa: BLE001 - 推理异常按不可用处理，不误判无人脸
        return None


def detect(path) -> dict:
    """返回 {"has_face": bool, "faces": int, "backend": ...}。"""
    selected = provider()
    if selected == UNAVAILABLE:
        return {"has_face": False, "faces": 0, "backend": UNAVAILABLE}
    faces = _detect_vision(path) if selected == VISION else _detect_yunet(path)
    if faces is None:
        return {"has_face": False, "faces": 0, "backend": UNAVAILABLE}
    return {"has_face": faces > 0, "faces": faces, "backend": selected}
