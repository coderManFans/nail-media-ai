"""REC-BR-004：几何测量只认可靠关键点，模型自报的比例一律作废。"""
import pytest

from nail_media.repository.recognition_runs import RecognitionRuns
from nail_media.service.recognition import measurement
from nail_media.service.recognition.service import RecognitionService

SHA = "c" * 64
PAYLOAD = {"nail_shape": "方圆甲", "nail_length": "中长甲",
           "shape_evidence": "前缘平直、两角圆润", "length_evidence": "游离缘约为甲床一半",
           "visible_nails": 3, "review_reasons": []}


class Analyzer:
    def __init__(self, payload=None):
        self.payload = dict(payload or PAYLOAD)

    def __call__(self, path, *, prompt, schema, model, references=()):
        return dict(self.payload)


@pytest.fixture
def service(tmp_path):
    return RecognitionService(Analyzer(), tmp_path / "runs.sqlite3")


KEYPOINTS = {"cuticle": (50, 100), "smile": (50, 60), "tip": (50, 20),
             "left": (30, 20), "right": (70, 20)}


def test_model_supplied_ratio_is_never_trusted(service, tmp_path):
    """模型没有量尺：它写 measured + ratio 0.9 也不能变成真实测量。"""
    service.analyzer = Analyzer({**PAYLOAD, "ratio": 0.9, "measurement_status": "measured"})
    result = service.run(SHA, tmp_path / "img.jpg")
    assert result.output["ratio"] is None
    assert result.output["measurement_status"] == "unavailable"
    assert "MEASUREMENT_UNAVAILABLE" in result.output["review_reasons"]
    # 甲长仍可由视觉证据判断（规则只约束"测量"），所以这里不强制复核
    assert result.status == "success" and result.issues == []
    flags = RecognitionRuns(service.runs.path).history(SHA)[0]["flags"]
    assert "MODEL_RATIO_IGNORED" in flags
    assert any(flag.startswith("MEASUREMENT_UNAVAILABLE:NO_KEYPOINTS") for flag in flags)


def test_reliable_keypoints_produce_a_real_measurement(service, tmp_path):
    result = service.run(SHA, tmp_path / "img.jpg", keypoints=KEYPOINTS)
    assert result.output["measurement_status"] == "measured"
    assert result.output["ratio"] == pytest.approx(1.0, abs=0.01)   # 40/40
    assert "MEASUREMENT_UNAVAILABLE" not in result.output["review_reasons"]


def test_measured_ratio_overrides_a_wrong_model_claim(service, tmp_path):
    service.analyzer = Analyzer({**PAYLOAD, "ratio": 0.1, "measurement_status": "measured"})
    result = service.run(SHA, tmp_path / "img.jpg", keypoints=KEYPOINTS)
    assert result.output["ratio"] == pytest.approx(1.0, abs=0.01)
    assert "MODEL_RATIO_IGNORED" in RecognitionRuns(service.runs.path).history(SHA)[0]["flags"]


def test_ambiguous_orientation_refuses_to_measure_instead_of_guessing():
    """甲根与前缘互换会让比例变成倒数，比"未知"更有害。"""
    decision = measurement.measure(None, image_path="x.jpg",
                                   detector=lambda path: (KEYPOINTS, "ORIENTATION_AMBIGUOUS"))
    assert decision["status"] == "unavailable"
    assert decision["reason"] == "ORIENTATION_AMBIGUOUS"


def test_detector_failure_is_reported_not_swallowed():
    def broken(path):
        raise RuntimeError("numpy exploded")
    decision = measurement.measure(None, image_path="x.jpg", detector=broken)
    assert decision["status"] == "unavailable" and decision["reason"] == "DETECTOR_ERROR"


def test_missing_smile_line_is_a_stable_reason():
    points = {**KEYPOINTS, "smile": None}
    decision = measurement.measure(points)
    assert decision["status"] == "unavailable" and decision["reason"] == "SMILE_NOT_VISIBLE"


def test_detector_is_off_unless_explicitly_enabled(monkeypatch):
    monkeypatch.delenv(measurement.ENV_ENABLE, raising=False)
    assert measurement.detector_enabled() is False
    monkeypatch.setenv(measurement.ENV_ENABLE, "1")
    assert measurement.detector_enabled() is True


def test_out_of_bound_keypoints_are_unmeasurable():
    shift = {key: (value[0] + 5000, value[1]) for key, value in KEYPOINTS.items()}
    decision = measurement.measure(shift, image_size=(200, 200))
    assert decision["status"] == "unavailable"
    assert decision["reason"] == "KEYPOINT_OUT_OF_BOUNDS"
