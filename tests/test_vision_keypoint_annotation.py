"""关键点标注：格式校验、以标注为真值的评测、训练集导出。"""
import json

import pytest

from nail_media.tool.vision import keypoint_annotation as ka

SIZE = (1000.0, 1000.0)


def record(sha="a" * 64, cuticle=(400, 500), smile=(700, 500), tip=(800, 500), **extra):
    """bed=300, free=100 → ratio=0.333（中长甲）。"""
    return {"version": 1, "image_sha": sha, "image_size": list(SIZE),
            "cuticle": list(cuticle), "smile": list(smile), "tip": list(tip), **extra}


def test_parse_computes_a_valid_annotation():
    annotation = ka.parse(record(annotator="alice"))
    assert annotation.points()["tip"] == (800.0, 500.0)
    assert annotation.annotator == "alice"


def test_rejects_out_of_order_points():
    with pytest.raises(ka.AnnotationError):
        ka.parse(record(smile=(900, 500)))  # 微笑线跑到前缘之外


def test_rejects_missing_or_out_of_bounds_points():
    with pytest.raises(ka.AnnotationError):
        ka.parse({"image_sha": "a" * 64, "image_size": [10, 10]})
    with pytest.raises(ka.AnnotationError):
        ka.parse(record(cuticle=(1200, 500)))


def test_roundtrip_and_last_write_wins(tmp_path):
    path = tmp_path / "annotations.jsonl"
    first = ka.parse(record(annotator="a"))
    ka.dump(path, {first.image_sha: first})
    fixed = ka.parse(record(tip=(760, 500), annotator="b"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(fixed.as_record()) + "\n")
    loaded = ka.load(path)
    assert loaded[first.image_sha].tip == (760.0, 500.0)
    assert loaded[first.image_sha].annotator == "b"


def test_score_uses_annotation_as_ground_truth():
    annotations = {annotation.image_sha: annotation for annotation in
                   (ka.parse(record("a" * 64)), ka.parse(record("b" * 64, cuticle=(410, 500),
                                                                smile=(690, 500), tip=(790, 500))))}
    # 完美预测器
    perfect = ka.score(annotations, lambda item: item.points())
    assert perfect["scored"] == 2 and perfect["failed"] == 0
    assert perfect["mean_max_point_error_px"] == 0
    assert perfect["length_match_rate"] == 1.0

    # 偏 40px 的预测器：点误差上升、档位可能仍然一致
    shifted = ka.score(annotations, lambda item: {k: (v[0] + 40, v[1]) for k, v in item.points().items()})
    assert shifted["mean_max_point_error_px"] == pytest.approx(40.0)


def test_score_counts_predictor_failures_without_penalising_accuracy():
    annotations = {a.image_sha: a for a in (ka.parse(record("a" * 64)), ka.parse(record("b" * 64)))}
    result = ka.score(annotations, lambda item: None)
    assert result["scored"] == 0 and result["failed"] == 2
    assert result["length_match_rate"] is None


def test_score_flags_a_wrong_length_band():
    annotations = {"a" * 64: ka.parse(record())}  # 真值 ratio 0.333 → 中长甲
    too_long = lambda item: {"cuticle": item.cuticle, "smile": (500, 500), "tip": (800, 500)}
    result = ka.score(annotations, too_long)  # 甲床 100 / 游离缘 300 → 长甲
    assert result["rows"][0]["truth_ratio"] == pytest.approx(0.3333, abs=0.001)
    assert result["rows"][0]["length_match"] is False


def test_export_training_normalises_points_into_the_crop(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    (images / ("a" * 64 + ".jpg")).write_bytes(b"x")
    annotations = {"a" * 64: ka.parse(record())}
    out = tmp_path / "train.jsonl"
    assert ka.export_training(annotations, images, out) == 1
    item = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert item["box"][0] < 400 and item["box"][2] > 800
    for name, (x, y) in item["points"].items():
        assert 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0, (name, x, y)


def test_load_missing_file_is_empty(tmp_path):
    assert ka.load(tmp_path / "nope.jsonl") == {}
