"""手部/甲面检测 adapter（EDIT2-BR-005）：MediaPipe 探测与结果规范化。

- 依赖缺失时 available() 返回 False 与明确原因；绝不假装检测成功；
- 默认 adapter 仅在显式安装 mediapipe（pyproject editing-ai extra）后可用；
- 测试可注入 adapter（提供 name 与 detect(image) -> list[dict]）。
"""
from __future__ import annotations

import importlib.util
from typing import Any

DEFAULT_MIN_CONFIDENCE = 0.5


class HandDetectionUnavailable(RuntimeError):
    pass


def available() -> tuple[bool, str | None]:
    try:
        spec = importlib.util.find_spec("mediapipe")
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return False, "缺少依赖 mediapipe（pip install '.[editing-ai]'）"
    return True, None


def _normalize_box(value: Any) -> dict[str, int]:
    if isinstance(value, dict):
        x, y = int(value["x"]), int(value["y"])
        width, height = int(value["width"]), int(value["height"])
    else:
        x, y, width, height = (int(round(float(item))) for item in list(value)[:4])
    if width <= 0 or height <= 0:
        raise ValueError("检测框尺寸必须为正")
    return {"x": x, "y": y, "width": width, "height": height}


def _normalize_keypoints(points: Any) -> list[dict[str, float]]:
    out: list[dict[str, float]] = []
    for point in points or []:
        if isinstance(point, dict):
            out.append({"x": float(point["x"]), "y": float(point["y"]),
                        "confidence": float(point.get("confidence", 1.0))})
        else:
            values = list(point)
            if len(values) < 2:
                continue
            out.append({"x": float(values[0]), "y": float(values[1]),
                        "confidence": float(values[2]) if len(values) > 2 else 1.0})
    return out


class MediaPipeHandAdapter:
    """MediaPipe Hands 适配器：只做检测，不生成/不修复像素。"""

    name = "mediapipe"

    def __init__(self, min_detection_confidence: float = DEFAULT_MIN_CONFIDENCE):
        ok, reason = available()
        if not ok:
            raise HandDetectionUnavailable(reason or "mediapipe 不可用")
        import mediapipe as mp

        self._mp = mp
        self._min = float(min_detection_confidence)

    def detect(self, image) -> list[dict[str, Any]]:
        import numpy as np

        rgb = np.asarray(image.convert("RGB"))
        height, width = rgb.shape[:2]
        hands = self._mp.solutions.hands
        results: list[dict[str, Any]] = []
        with hands.Hands(static_image_mode=True, max_num_hands=4,
                         min_detection_confidence=self._min) as detector:
            detected = detector.process(rgb)
            if not detected.multi_hand_landmarks:
                return []
            handedness = detected.multi_handedness or []
            for index, landmarks in enumerate(detected.multi_hand_landmarks):
                xs = [point.x * width for point in landmarks.landmark]
                ys = [point.y * height for point in landmarks.landmark]
                x0, y0 = max(0, int(min(xs))), max(0, int(min(ys)))
                x1, y1 = min(width, int(max(xs))), min(height, int(max(ys)))
                confidence = 0.0
                if index < len(handedness) and handedness[index].classification:
                    confidence = float(handedness[index].classification[0].score)
                results.append({
                    "bbox": [x0, y0, max(1, x1 - x0), max(1, y1 - y0)],
                    "confidence": confidence,
                    "keypoints": [[p.x * width, p.y * height, p.visibility] for p in landmarks.landmark],
                })
        return results


def detect(image, *, adapter: Any = None,
           min_confidence: float = DEFAULT_MIN_CONFIDENCE) -> dict[str, Any]:
    """检测手部/甲面候选；结果含像素坐标 bbox、keypoints、confidence 与甲面候选。"""
    if adapter is None:
        ok, reason = available()
        if not ok:
            raise HandDetectionUnavailable(reason or "mediapipe 不可用")
        adapter = MediaPipeHandAdapter(min_confidence)
    try:
        raw = adapter.detect(image)
    except HandDetectionUnavailable:
        raise
    except Exception as error:  # noqa: BLE001 - adapter 异常必须 fail-closed
        raise HandDetectionUnavailable(f"手部检测失败：{type(error).__name__}: {error}") from error
    if not isinstance(raw, list):
        raise HandDetectionUnavailable("手部检测返回结构不合法")
    hands: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise HandDetectionUnavailable("手部检测项结构不合法")
        hands.append({
            "bbox": _normalize_box(item.get("bbox")),
            "confidence": float(item.get("confidence", 0.0)),
            "keypoints": _normalize_keypoints(item.get("keypoints")),
            "nail_boxes": [_normalize_box(box) for box in item.get("nail_boxes") or []],
            "occluded": bool(item.get("occluded", False)),
            "foot": bool(item.get("foot", False)),
        })
    return {"hands": hands, "available": True, "adapter": str(getattr(adapter, "name", "custom"))}
