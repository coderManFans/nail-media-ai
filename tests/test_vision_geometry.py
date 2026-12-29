"""N05 几何测量测试：全部用确定性关键点，不依赖模型。"""
import pytest

from nail_media.tool.vision import geometry as geo


def kp(cuticle=(100, 100), smile=(100, 160), tip=(100, 200), left=(80, 200), right=(120, 200)):
    return {"cuticle": cuticle, "smile": smile, "tip": tip, "left": left, "right": right}


def test_ratio_matches_definition():
    ratio, status = geo.free_edge_ratio((100, 100), (100, 160), (100, 200))
    assert status == "measured"
    assert ratio == 0.6667  # 40 / 60


def test_measure_maps_to_working_thresholds():
    assert geo.measure(kp(smile=(100, 190), tip=(100, 200)))["length"] == "短甲"
    assert geo.measure(kp(smile=(100, 175), tip=(100, 200)))["length"] == "中长甲"  # 25/75
    assert geo.measure(kp(cuticle=(100, 50), smile=(100, 110), tip=(100, 200)))["length"] == "长甲"  # 90/60


def test_no_free_edge_is_short_not_negative():
    result = geo.measure(kp(smile=(100, 200), tip=(100, 200)))
    assert result["ratio"] == 0.0 and result["length"] == "短甲"


@pytest.mark.parametrize("points, reason", [
    (((100, 100), (100, 100), (100, 100)), "NAIL_TOO_SMALL"),
    (((100, 100), (100, 105), (100, 200)), "BED_TOO_SHORT"),
    (((100, 100), (100, 230), (100, 200)), "SMILE_BEYOND_TIP"),
    (((100, 100), (100, 160), (100, 700)), "RATIO_IMPLAUSIBLE"),
    (((100, 100), (200, 160), (100, 200)), "SMILE_OFF_AXIS"),
    (((200, 100), (200, 160), (200, 200)), "KEYPOINT_OUT_OF_BOUNDS"),
])
def test_unmeasurable_cases_return_reason(points, reason):
    kwargs = {"image_size": (120, 500)} if reason == "KEYPOINT_OUT_OF_BOUNDS" else {}
    ratio, status = geo.free_edge_ratio(*points, **kwargs)
    assert ratio is None
    assert status == reason


def test_invalid_keypoints_are_rejected():
    assert geo.free_edge_ratio("bad", (100, 160), (100, 200)) == (None, "INVALID_KEYPOINT")
    assert geo.free_edge_ratio((float("nan"), 1), (100, 160), (100, 200)) == (None, "INVALID_KEYPOINT")
    assert geo.free_edge_ratio((1,), (100, 160), (100, 200)) == (None, "INVALID_KEYPOINT")


def test_ratio_ignores_perpendicular_geometry_noise():
    """轻微斜置不影响 ratio（投影计算）。"""
    ratio, status = geo.free_edge_ratio((100, 100), (103, 160), (106, 200))
    assert status == "measured" and 0.6 < ratio < 0.75


def test_width_and_length_width_ratio():
    assert geo.nail_width((80, 200), (120, 200)) == 40
    assert geo.length_width_ratio(kp()) == 2.5
    with pytest.raises(ValueError):
        geo.nail_width((80, 200), (80, 200))
    assert geo.length_width_ratio({"cuticle": (0, 0)}) is None


def test_roi_is_clamped_and_validated():
    box, reason = geo.roi(kp(), (200, 300))
    assert reason == "ok"
    assert box[0] >= 0 and box[1] >= 0 and box[2] <= 200 and box[3] <= 300
    assert box[2] > box[0] and box[3] > box[1]

    box, reason = geo.roi(kp(), (110, 210))
    assert reason == "ok" and box[2] <= 110 and box[3] <= 210

    assert geo.roi({"cuticle": (0, 0)}, (200, 300)) == (None, "INVALID_KEYPOINT")


def test_roi_too_small_when_span_tiny():
    box, reason = geo.roi({"cuticle": (10, 10), "smile": (10, 12), "tip": (10, 14)}, (100, 100))
    assert box is None and reason == "ROI_TOO_SMALL"


def test_feasibility_only_checks_resolution():
    assert geo.feasibility((1024, 768)) == (True, "ok")
    assert geo.feasibility((320, 400)) == (True, "ok")
    assert geo.feasibility((48, 400)) == (False, "RESOLUTION_TOO_LOW")


def test_geometry_never_used_for_shape_decision():
    """几何模块不得导入形状枚举：甲型仍由规则+证据决定。"""
    import inspect
    source = inspect.getsource(geo)
    for shape in ("方圆甲", "杏仁甲", "棺材甲", "尖甲"):
        assert shape not in source
