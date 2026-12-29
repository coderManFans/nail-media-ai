"""关键点检测：合成图上的几何正确性 + 失败原因码稳定性。"""
import numpy as np
import pytest
from PIL import Image, ImageDraw

from nail_media.tool.vision import keypoints, geometry


def synth(tmp_path, *, total_length=140, width=56, free_ratio=0.35, free_value=225,
          nail_value=150, background=(215, 170, 140), name="nail.png"):
    """合成一张"指甲"：椭圆甲面 + 前缘一段更亮的游离缘（`free_value=None` 表示无色差）。

    `free_ratio` 按标准定义 = 游离缘长度 / 甲床长度（不是占全长比例）。
    """
    bed = int(round(total_length / (1 + free_ratio)))
    length = bed + int(round(bed * free_ratio))
    height, width_px = width + 80, length + 80
    canvas = np.zeros((height, width_px, 3), dtype=np.uint8)
    canvas[:, :] = background
    ys, xs = np.mgrid[0:height, 0:width_px]
    x0, y0 = 40, 40
    ellipse = (((xs - (x0 + length / 2)) / (length / 2)) ** 2 +
               ((ys - (y0 + width / 2)) / (width / 2)) ** 2) <= 1.0
    canvas[ellipse] = (nail_value, nail_value - 20, nail_value - 40)
    if free_value is not None:
        free = ellipse & (xs >= x0 + bed)
        canvas[free] = (free_value, free_value - 5, free_value - 10)
    path = tmp_path / name
    Image.fromarray(canvas).save(path)
    return path, (length, width, free_ratio)


def hint(path):
    """给一个"甲根在左侧"的提示（真实链路里由指尖/手部检测或标注给出）。"""
    with Image.open(path) as image:
        width, height = image.size
    return (2.0, height / 2)


def test_detects_keypoints_on_a_clear_nail(tmp_path):
    path, (length, width, free_ratio) = synth(tmp_path)
    points, reason = keypoints.detect(path, proximal=hint(path))
    assert reason is None, reason
    measured = keypoints.measure(points, image_size=(300, 200))
    assert measured["status"] == "measured", (points, measured)
    # 合成图的 ratio 是 0.35（游离缘/甲床），检测值应落在同一档位
    assert measured["ratio"] == pytest.approx(free_ratio, abs=0.12)


def test_uniform_nail_reports_missing_smile_instead_of_guessing(tmp_path):
    path, _ = synth(tmp_path, free_value=None)
    points, reason = keypoints.detect(path, proximal=hint(path))
    assert points is not None
    assert reason == keypoints.SMILE_NOT_VISIBLE
    measured = keypoints.measure(points)
    assert measured["ratio"] is None


def test_tiny_nail_is_not_measurable(tmp_path):
    path, _ = synth(tmp_path, total_length=16, width=6)
    points, reason = keypoints.detect(path, proximal=hint(path))
    if points is None:
        assert reason in (keypoints.NO_NAIL_FOUND, keypoints.NAIL_SHAPE_UNUSUAL)
        return
    measured = keypoints.measure(points)
    assert measured["ratio"] is None
    assert measured["status"] != "measured"


def test_blank_image_reports_no_nail(tmp_path):
    image = Image.new("RGB", (240, 240), (200, 200, 200))
    path = tmp_path / "blank.png"
    image.save(path)
    points, reason = keypoints.detect(path, proximal=(2.0, 120.0))
    assert points is None
    assert reason in (keypoints.NO_NAIL_FOUND, keypoints.NAIL_SHAPE_UNUSUAL, keypoints.SMILE_NOT_VISIBLE)


def test_unreadable_file_reports_stable_code(tmp_path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"not an image")
    assert keypoints.detect(path) == (None, keypoints.UNREADABLE_IMAGE)


def test_detection_is_deterministic(tmp_path):
    path, _ = synth(tmp_path)
    first = keypoints.detect(path, proximal=hint(path))
    second = keypoints.detect(path, proximal=hint(path))
    assert first == second


def test_proximal_hint_controls_orientation(tmp_path):
    path, _ = synth(tmp_path)
    left_hint, _ = keypoints.detect(path, proximal=hint(path))
    right_hint, _ = keypoints.detect(path, proximal=(200.0, hint(path)[1]))
    # 两侧提示得到的甲根/前缘应互为相反端
    assert abs(left_hint["cuticle"][0] - right_hint["cuticle"][0]) > 40
    assert abs(left_hint["cuticle"][0] - right_hint["tip"][0]) < 30


def test_without_a_hint_ambiguous_orientation_is_reported(tmp_path):
    """两端宽度接近时不得猜方向（否则 ratio 会取倒数）。"""
    path, _ = synth(tmp_path, free_value=None)
    points, reason = keypoints.detect(path)
    assert points is not None
    assert reason == keypoints.ORIENTATION_AMBIGUOUS
    assert keypoints.measure(points, orientation_ambiguous=True)["ratio"] is None


def test_mask_keypoints_bounds():
    mask = np.zeros((100, 160), dtype=bool)
    mask[40:60, 30:130] = True
    points, reason = keypoints.keypoints_from_mask(mask, proximal=(0.0, 50.0))
    assert reason is None
    for name in ("cuticle", "tip", "left", "right"):
        x, y = points[name]
        assert 0 <= x < 160 and 0 <= y < 100
    assert points["tip"][0] - points["cuticle"][0] > 80


def test_nail_mask_rejects_low_resolution(tmp_path):
    image = Image.new("RGB", (40, 40), (10, 10, 10))
    path = tmp_path / "small.png"
    image.save(path)
    assert keypoints.detect(path) == (None, keypoints.LOW_RESOLUTION)
