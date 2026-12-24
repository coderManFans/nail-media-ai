"""甲长几何测量（纯确定性计算，不含任何模型判断）。

关键点约定（图像坐标系，像素）：
- `cuticle`：甲根中点（甲小皮一侧）
- `smile`：微笑线中点（甲床与游离缘分界）
- `tip`：前缘中点
- `left` / `right`：前缘左右两角（用于宽度与 ROI，可选）

ratio = |tip - smile| / |smile - cuticle|，即"游离缘长度 / 甲床长度"。
该值只在关键点可靠时计算；任何越界、共线、过短、次序错乱都返回不可测量。

阈值 0.2 / 0.5 是标准 v0.2 的**工作值**（D-NR-02），校准后需同步更新。
"""
import math

LENGTH_BY_RATIO = ((0.2, "短甲"), (0.5, "中长甲"), (float("inf"), "长甲"))
MIN_BED_PX = 12.0
MIN_ROI_PX = 32
MIN_IMAGE_SIDE = 64
MAX_FREE_TO_BED = 3.0


def expected_length(ratio):
    """按工作阈值把 ratio 映射到甲长；ratio 为 None 时返回 None。"""
    if ratio is None:
        return None
    for upper, label in LENGTH_BY_RATIO:
        if ratio <= upper:
            return label
    return None


def _point(value):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError("关键点必须是二元组")
    x, y = float(value[0]), float(value[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError("关键点必须是有限数值")
    return x, y


def _projection(point, origin, axis, norm):
    return ((point[0] - origin[0]) * axis[0] + (point[1] - origin[1]) * axis[1]) / norm


def free_edge_ratio(cuticle, smile, tip, *, image_size=None, min_bed_px=MIN_BED_PX):
    """计算游离缘比例；不可测量时返回 (None, 原因码)。"""
    try:
        root, mid, front = _point(cuticle), _point(smile), _point(tip)
    except (TypeError, ValueError):
        return None, "INVALID_KEYPOINT"

    if image_size is not None:
        width, height = float(image_size[0]), float(image_size[1])
        for point in (root, mid, front):
            if not (0 <= point[0] <= width and 0 <= point[1] <= height):
                return None, "KEYPOINT_OUT_OF_BOUNDS"

    axis = (front[0] - root[0], front[1] - root[1])
    norm = math.hypot(*axis)
    if norm < min_bed_px * 2:
        return None, "NAIL_TOO_SMALL"

    bed = _projection(mid, root, axis, norm)
    free = _projection(front, root, axis, norm) - bed
    if bed < min_bed_px:
        return None, "BED_TOO_SHORT"
    if free < 0:
        return None, "SMILE_BEYOND_TIP"
    if free > bed * MAX_FREE_TO_BED:
        return None, "RATIO_IMPLAUSIBLE"

    # 微笑线偏离中轴过多意味着关键点错位（透视或标注错误）
    offset = abs((mid[0] - root[0]) * axis[1] - (mid[1] - root[1]) * axis[0]) / norm
    if offset > max(bed * 0.5, 4.0):
        return None, "SMILE_OFF_AXIS"

    ratio = free / bed
    return round(ratio, 4), "measured"


def measure(keypoints, *, image_size=None):
    """一次性测量；返回含 ratio、甲长档位、状态与原因的结构。"""
    ratio, status = free_edge_ratio(keypoints.get("cuticle"), keypoints.get("smile"),
                                    keypoints.get("tip"), image_size=image_size)
    return {"ratio": ratio, "status": status,
            "length": expected_length(ratio) if ratio is not None else None}


def nail_width(left, right):
    """前缘宽度；两点重合视为无效。"""
    x1, y1 = _point(left)
    x2, y2 = _point(right)
    width = math.hypot(x2 - x1, y2 - y1)
    if width <= 0:
        raise ValueError("两角重合，宽度无效")
    return width


def length_width_ratio(keypoints):
    """长度/宽度比，仅作甲型辅助提示，不单独决定甲型。"""
    try:
        axis_len = math.hypot(keypoints["tip"][0] - keypoints["cuticle"][0],
                              keypoints["tip"][1] - keypoints["cuticle"][1])
        width = nail_width(keypoints["left"], keypoints["right"])
    except (KeyError, TypeError, ValueError):
        return None
    if width <= 0:
        return None
    return round(axis_len / width, 4)


def roi(keypoints, image_size, *, margin=0.2, min_px=MIN_ROI_PX):
    """由关键点生成裁剪框（clamp 到图像内）；返回 (box, reason)。"""
    names = ["cuticle", "smile", "tip"] + [n for n in ("left", "right") if n in keypoints]
    try:
        points = [_point(keypoints[name]) for name in names]
    except (KeyError, TypeError, ValueError):
        return None, "INVALID_KEYPOINT"
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
    pad_x, pad_y = max(span_x * margin, 4.0), max(span_y * margin, 4.0)
    width, height = float(image_size[0]), float(image_size[1])
    box = (max(0, int(min(xs) - pad_x)), max(0, int(min(ys) - pad_y)),
           min(int(width), int(max(xs) + pad_x) + 1), min(int(height), int(max(ys) + pad_y) + 1))
    if box[2] - box[0] < min_px or box[3] - box[1] < min_px:
        return None, "ROI_TOO_SMALL"
    return box, "ok"


def feasibility(image_size, *, min_side=MIN_IMAGE_SIDE):
    """图像分辨率是否足以做几何测量（只判断像素，不判断是否拍到指甲）。"""
    width, height = int(image_size[0]), int(image_size[1])
    if min(width, height) < min_side:
        return False, "RESOLUTION_TOO_LOW"
    return True, "ok"