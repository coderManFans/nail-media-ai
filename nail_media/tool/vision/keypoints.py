"""甲型/甲长关键点检测（纯确定性 CV，不用任何大模型）。

存在的理由：V3 的甲长依赖 `geometry.free_edge_ratio`，而"未知"大量来自拿不到 ratio。
本模块负责把一张图变成 `geometry` 需要的关键点：

    cuticle（甲根中点）→ smile（微笑线中点）→ tip（前缘中点），外加 left/right 两角

能力边界（必须诚实对待）：
- 只用颜色聚类 + 形态学 + 投影几何，**没有任何训练数据**；
- 指甲颜色与肤色接近、强反光、重叠多指、俯视透视时会失败，失败一律返回稳定原因码，
  绝不猜关键点（对应标准 §1.4「证据不足即未知」）；
- 微笑线只有存在可见色差（裸色/未涂/法式的游离缘）时才能定位；
  纯色满涂的指甲在物理上不可测，返回 `SMILE_NOT_VISIBLE` 而不是编一个比例。

稳定性约定：同一张图、同一参数，输出逐位相同（无随机初始化：k-means 用确定性初始点）。
"""
from __future__ import annotations

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

MAX_SIDE = 640
CLUSTERS = 4
KMEANS_ITERATIONS = 12
MIN_AREA_FRACTION = 0.004
MAX_AREA_FRACTION = 0.30
MIN_ASPECT, MAX_ASPECT = 1.15, 5.0
MIN_SOLIDITY = 0.80
MIN_SMILE_CONTRAST = 6.0
MIN_FREE_FRACTION = 0.05
MAX_FREE_FRACTION = 0.75
SMILE_SEARCH_START = 0.3

# 稳定失败原因码（与 geometry 的码表不重叠，便于区分"检测不到"与"算不出来"）
NO_NAIL_FOUND = "NO_NAIL_FOUND"
NAIL_SHAPE_UNUSUAL = "NAIL_SHAPE_UNUSUAL"
SMILE_NOT_VISIBLE = "SMILE_NOT_VISIBLE"
ORIENTATION_AMBIGUOUS = "ORIENTATION_AMBIGUOUS"
LOW_RESOLUTION = "LOW_RESOLUTION"
UNREADABLE_IMAGE = "UNREADABLE_IMAGE"


def load_rgb(path, *, max_side=MAX_SIDE):
    """读图并按最长边缩放；读不出来返回 (None, UNREADABLE_IMAGE)。"""
    try:
        with Image.open(path) as handle:
            image = handle.convert("RGB")
    except Exception:
        return None, UNREADABLE_IMAGE
    if min(image.size) < 64:
        return None, LOW_RESOLUTION
    if max(image.size) > max_side:
        scale = max_side / max(image.size)
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                             Image.LANCZOS)
    return np.asarray(image, dtype=np.float32), None


def _kmeans(pixels, k, iterations=KMEANS_ITERATIONS):
    """确定性 k-means：以分位数初始化，避免随机种子导致结果漂移。"""
    quantiles = np.linspace(0.1, 0.9, k)
    centers = np.stack([np.quantile(pixels, q, axis=0) for q in quantiles])
    labels = np.zeros(len(pixels), dtype=np.int32)
    for _ in range(iterations):
        distances = ((pixels[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        labels = distances.argmin(axis=1)
        for index in range(k):
            member = pixels[labels == index]
            if len(member):
                centers[index] = member.mean(axis=0)
    return labels, centers


def _mask_stats(mask):
    """连通域统计；返回 (label_array, [(label, area, solidity, aspect)], score 用信息)。"""
    filled = ndi.binary_closing(ndi.binary_opening(mask, np.ones((3, 3))), np.ones((5, 5)))
    labeled, count = ndi.label(filled)
    stats = []
    for index in range(1, count + 1):
        ys, xs = np.nonzero(labeled == index)
        area = len(xs)
        if area == 0:
            continue
        span_x = xs.max() - xs.min() + 1
        span_y = ys.max() - ys.min() + 1
        aspect = max(span_x, span_y) / max(1, min(span_x, span_y))
        hull_area = _hull_area(xs, ys)
        solidity = area / hull_area if hull_area > 0 else 0.0
        stats.append({"label": index, "area": area, "aspect": float(aspect),
                      "solidity": float(solidity), "bbox": (xs.min(), ys.min(), xs.max(), ys.max())})
    return labeled, stats


def _hull_area(xs, ys):
    """凸包面积（Andrew monotone chain），用于实心度。"""
    points = sorted(set(zip(xs.tolist(), ys.tolist())))
    if len(points) < 3:
        return 0.0

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for point in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    for point in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    hull = lower[:-1] + upper[:-1]
    area = 0.0
    for i in range(len(hull)):
        x1, y1 = hull[i]
        x2, y2 = hull[(i + 1) % len(hull)]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2


def _merge_adjacent(mask, cluster_masks, *, background, rounds=3):
    """把与 mask 相邻的非背景色簇整片并入。

    整片指甲常因高光/游离缘被切成两个颜色；背景簇永远不并入，否则掩膜会蔓延到全图。
    """
    merged = mask.copy()
    for _ in range(rounds):
        grown = ndi.binary_dilation(merged, np.ones((3, 3)), iterations=2)
        added = False
        for index, other in enumerate(cluster_masks):
            if index == background or not (other & grown).any():
                continue
            # 只要求"贴住主体"，然后整片并入；背景簇已排除
            if other.mean() > 0.5:
                continue
            merged |= other
            added = True
        if not added:
            break
    return merged


def nail_mask(rgb, *, clusters=CLUSTERS):
    """颜色聚类后挑出最像"单个指甲"的连通域；返回 (mask, None) 或 (None, 原因码)。"""
    height, width = rgb.shape[:2]
    pixels = rgb.reshape(-1, 3)
    labels, _ = _kmeans(pixels, clusters)
    labels = labels.reshape(height, width)
    best = None
    cluster_masks = [(labels == index) for index in range(clusters)]
    # 背景 = 贴边像素最多的色簇
    border = np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]])
    background = int(np.bincount(border, minlength=clusters).argmax())
    for index in range(clusters):
        mask = labels == index
        fraction = mask.mean()
        if not MIN_AREA_FRACTION <= fraction <= MAX_AREA_FRACTION:
            continue
        labeled, stats = _mask_stats(mask)
        for info in stats:
            if not MIN_ASPECT <= info["aspect"] <= MAX_ASPECT:
                continue
            if info["solidity"] < MIN_SOLIDITY:
                continue
            x0, y0, x1, y1 = info["bbox"]
            aspect_penalty = abs(np.log(info["aspect"] / 2.0))
            score = info["solidity"] * np.sqrt(info["area"]) / (1 + aspect_penalty)
            if best is None or score > best[0]:
                best = (score, labeled == info["label"])
    if best is None:
        return None, NO_NAIL_FOUND
    return _merge_adjacent(best[1], cluster_masks, background=background), None


def keypoints_from_mask(mask, *, proximal=None):
    """把指甲掩膜变成关键点；`proximal` 给出甲根方向提示时更可靠。

    返回 (keypoints, None) 或 (None, 原因码)。
    """
    ys, xs = np.nonzero(mask)
    if len(xs) < 200:
        return None, NO_NAIL_FOUND
    points = np.stack([xs, ys], axis=1).astype(np.float64)
    center = points.mean(axis=0)
    centered = points - center
    covariance = np.cov(centered.T)
    values, vectors = np.linalg.eigh(covariance)
    axis = vectors[:, int(np.argmax(values))]
    if axis[0] < 0 or (axis[0] == 0 and axis[1] < 0):
        axis = -axis  # 归一化方向，保证结果确定
    normal = np.array([-axis[1], axis[0]])
    along = centered @ axis
    across = centered @ normal

    # 决定哪一端是甲根：有提示时以提示为准，否则退回"较宽一端更靠近甲根"的形态学先验
    ambiguous = False
    if proximal is not None:
        cuticle_at_max = np.dot(np.asarray(proximal, dtype=float) - center, axis) >= 0
    else:
        # 端点处的宽度噪声大，改看两端内侧的宽度：指甲多在甲根一侧更宽
        high_width = _width_at(points, axis, normal, from_low=False)
        low_width = _width_at(points, axis, normal, from_low=True)
        cuticle_at_max = high_width > low_width
        # 两端宽度接近时方向不可判：宁可报歧义，也不做 50/50 的猜测
        ambiguous = abs(high_width - low_width) <= 0.05 * max(high_width, low_width, 1.0)
    if cuticle_at_max:
        axis, along = -axis, -along
        normal, across = np.array([-axis[1], axis[0]]), centered @ np.array([-axis[1], axis[0]])

    cuticle = center + axis * along.min()
    tip = center + axis * along.max()
    width = _mask_width(points, axis, normal)
    if width <= 1:
        return None, NAIL_SHAPE_UNUSUAL
    mid = along.min() + (along.max() - along.min()) * 0.5
    band = np.abs(along - mid) <= max(2.0, (along.max() - along.min()) * 0.05)
    left = center + axis * mid + normal * across[band].min()
    right = center + axis * mid + normal * across[band].max()
    return ({"cuticle": tuple(cuticle), "tip": tuple(tip),
             "left": tuple(left), "right": tuple(right)},
            ORIENTATION_AMBIGUOUS if ambiguous else None)


def _width_at(points, axis, normal, *, from_low, tolerance=None, relative_from_end=0.15):
    """两端内侧的横向宽度（端点极值噪声大，往内让 15% 再看）。"""
    spread = points @ axis
    low, high = spread.min(), spread.max()
    span = high - low
    inset = relative_from_end * span
    position = (low + inset) if from_low else (high - inset)
    tolerance = tolerance if tolerance is not None else max(1.0, span * 0.08)
    band = np.abs(spread - position) <= tolerance
    if not band.any():
        return 0.0
    values = points[band] @ normal
    return float(values.max() - values.min())


def _mask_width(points, axis, normal):
    values = points @ normal
    return float(values.max() - values.min())


def locate_smile(rgb, mask, keypoints):
    """沿中轴找"甲床/游离缘"的交界：取绿色通道沿轴的梯度峰值。

    只在存在可见色差时成立；找不到足够强的边界就返回 (None, SMILE_NOT_VISIBLE)。
    """
    ys, xs = np.nonzero(mask)
    gray = rgb.mean(axis=2)
    cuticle = np.asarray(keypoints["cuticle"], dtype=float)
    tip = np.asarray(keypoints["tip"], dtype=float)
    axis = tip - cuticle
    length = float(np.hypot(*axis))
    if length < 8:
        return None, SMILE_NOT_VISIBLE
    axis /= length
    samples = []
    steps = max(8, int(length))
    for position in np.linspace(0, length, steps):
        point = cuticle + axis * position
        x, y = int(round(point[0])), int(round(point[1]))
        if not (0 <= y < mask.shape[0] and 0 <= x < mask.shape[1]):
            continue
        samples.append(gray[y, x])
    if len(samples) < 8:
        return None, SMILE_NOT_VISIBLE
    profile = ndi.gaussian_filter1d(np.asarray(samples, dtype=np.float32), 1.5)
    gradient = np.abs(np.gradient(profile))
    # 微笑线只会出现在中段之后：从 30% 处往后找，避免把甲根边缘当成交界
    start = int(len(gradient) * SMILE_SEARCH_START)
    if start >= len(gradient):
        return None, SMILE_NOT_VISIBLE
    index = int(np.argmax(gradient[start:])) + start
    if gradient[index] < MIN_SMILE_CONTRAST:
        return None, SMILE_NOT_VISIBLE
    fraction = index / max(1, len(gradient) - 1)
    if not MIN_FREE_FRACTION <= 1 - fraction <= MAX_FREE_FRACTION:
        return None, SMILE_NOT_VISIBLE
    smile = cuticle + axis * (fraction * length)
    return tuple(smile), None


def detect(image, *, proximal=None):
    """从图片或 RGB 数组得到关键点；返回 (keypoints, reason)。

    `proximal` 可传入"甲根大致方向"的点（例如指尖检测或人工标注），
    不传则用"较宽端为甲根"的形态学先验。
    """
    if isinstance(image, (str, bytes)):
        pass
    if isinstance(image, np.ndarray):
        rgb, error = image, None
    else:
        rgb, error = load_rgb(image)
    if rgb is None:
        return None, error
    mask, reason = nail_mask(rgb)
    if mask is None:
        return None, reason
    keypoints, reason = keypoints_from_mask(mask, proximal=proximal)
    if keypoints is None:
        return None, reason
    if reason == ORIENTATION_AMBIGUOUS:
        return {**keypoints, "smile": None}, reason
    smile, reason = locate_smile(rgb, mask, keypoints)
    if smile is None:
        return {**keypoints, "smile": None}, reason
    return {**keypoints, "smile": smile}, None

def measure(points, *, image_size=None, orientation_ambiguous=False):
    """与 `geometry.measure` 一致，但把"检不到微笑线/方向不确定"表达成稳定原因码。

    方向不确定时必须拒测：甲根与前缘互换会让 ratio 变成倒数，比"未知"更有害。
    """
    from nail_media.tool.vision import geometry

    if orientation_ambiguous:
        return {"ratio": None, "status": ORIENTATION_AMBIGUOUS, "length": None}
    if not points or points.get("smile") is None:
        return {"ratio": None, "status": SMILE_NOT_VISIBLE, "length": None}
    return geometry.measure(points, image_size=image_size)
