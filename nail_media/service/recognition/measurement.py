"""V3 几何测量的唯一入口：只有可靠关键点才算"可测量"。

REC-BR-004 的两条硬要求：
1. 几何测量只接受可靠定位的关键点；
2. 关键点缺失/遮挡/透视严重时返回"不可测量"，**不得由模型自评置信度推导比例，也不得伪造关键点**。

因此本模块做三件事：
- 把模型自己写的 `ratio` / `measurement_status` 一律丢掉（模型没有量尺，它给的比例是编的）；
- 有可靠关键点时用 `geometry.measure`（纯确定性）算出比例；
- 拿不到关键点时返回"不可测量" + 稳定原因码，并要求审核原因里出现 `MEASUREMENT_UNAVAILABLE`。

检测器（`tool/vision/keypoints.py`）实测可测量率只有 32.5%，所以生产默认**不启用**，
只有显式开启 `NAIL_MEDIA_V3_MEASUREMENT=1` 才调用；未启用时的原因码是 `NO_KEYPOINTS`。
"""
from __future__ import annotations

import os

from nail_media.model.recognition_schema import MEASUREMENT_UNAVAILABLE

FLAG_MODEL_RATIO_IGNORED = "MODEL_RATIO_IGNORED"
FLAG_MEASUREMENT_UNAVAILABLE = "MEASUREMENT_UNAVAILABLE"
ENV_ENABLE = "NAIL_MEDIA_V3_MEASUREMENT"


def detector_enabled() -> bool:
    return os.environ.get(ENV_ENABLE, "").strip() in ("1", "true", "yes", "on")


def default_detector():
    """延迟导入：识别服务不该在 import 时就拉起 numpy/scipy。"""
    from nail_media.tool.vision import keypoints
    return keypoints.detect


def unavailable(reason: str) -> dict:
    return {"ratio": None, "status": "unavailable", "length": None, "reason": reason or "NO_KEYPOINTS"}


def measure(keypoints=None, *, image_path=None, image_size=None, detector=None) -> dict:
    """返回 `{ratio, status, length, reason}`；`status` 取 `measured` / `unavailable`。"""
    reason = "NO_KEYPOINTS"
    orientation_ambiguous = False
    if keypoints is None and detector is not None and image_path is not None:
        found, found_reason = _safe_detect(detector, image_path)
        keypoints = found
        reason = found_reason or (None if found else "NO_KEYPOINTS")
        orientation_ambiguous = reason == "ORIENTATION_AMBIGUOUS"
    if not keypoints:
        return unavailable(reason)
    from nail_media.tool.vision import geometry, keypoints as keypoint_tool

    result = keypoint_tool.measure(keypoints, image_size=image_size,
                                   orientation_ambiguous=orientation_ambiguous)
    if result.get("ratio") is None:
        return unavailable(result.get("status") or "KEYPOINT_UNUSABLE")
    ratio = result["ratio"]
    return {"ratio": ratio, "status": "measured", "length": geometry.expected_length(ratio),
            "reason": "measured"}


def _safe_detect(detector, image_path):
    try:
        found = detector(image_path)
    except Exception:
        return None, "DETECTOR_ERROR"
    if isinstance(found, tuple) and len(found) == 2:
        points, reason = found
        return (points if isinstance(points, dict) else None), (reason or None)
    return (found if isinstance(found, dict) else None), None


def apply_to(output, decision: dict) -> list[str]:
    """把确定性测量的结论写回输出，返回需要记录的 flags。

    模型给的比例一律替换：它没有量尺，那个数字是"看起来像测量"的幻觉。
    """
    flags: list[str] = []
    claimed_ratio = output.ratio
    if decision["status"] == "measured":
        output.ratio = decision["ratio"]
        output.measurement_status = "measured"
        if claimed_ratio is not None and abs(claimed_ratio - decision["ratio"]) > 1e-6:
            flags.append(FLAG_MODEL_RATIO_IGNORED)
        return flags
    if claimed_ratio is not None:
        flags.append(FLAG_MODEL_RATIO_IGNORED)
    output.ratio = None
    output.measurement_status = "unavailable"
    reasons = list(output.review_reasons or [])
    if MEASUREMENT_UNAVAILABLE not in reasons:
        reasons.append(MEASUREMENT_UNAVAILABLE)
    output.review_reasons = reasons
    flags.append(f"{FLAG_MEASUREMENT_UNAVAILABLE}:{decision['reason']}")
    return flags