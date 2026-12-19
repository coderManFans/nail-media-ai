"""N04 输出契约与校验测试：负例优先，全部离线执行。"""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from nail_media.model.recognition_schema import (
    LENGTH_UNCERTAIN,
    MEASUREMENT_UNAVAILABLE,
    MIXED,
    SHAPE_UNCERTAIN,
    SINGLE_NAIL,
    RecognitionOutput,
    RecognitionRun,
)
from nail_media.tool.vision.recognition_validator import expected_length, validate

SCHEMA = Path("sdd/specs/nail-recognition-v3-design/skills/nail-image-recognition/schemas/output.schema.json")


def ok(**changes):
    base = dict(nail_shape="方圆甲", nail_length="中长甲",
                shape_evidence="前缘平直、两角圆润", length_evidence="游离缘约为甲床一半",
                ratio=0.35, visible_nails=4, measurement_status="measured", review_reasons=[])
    return RecognitionOutput.model_validate(base | changes)


def test_valid_output_has_no_issues():
    assert validate(ok()) == []


def test_enum_is_locked():
    with pytest.raises(ValidationError):
        ok(nail_shape="梯形甲")
    with pytest.raises(ValidationError):
        ok(nail_length="超长甲")
    with pytest.raises(ValidationError):
        ok(visible_nails=21)
    with pytest.raises(ValidationError):
        ok(ratio=-0.1)
    with pytest.raises(ValidationError):
        ok(extra_field=1)


def test_schema_matches_skill_contract():
    skill = json.loads(SCHEMA.read_text(encoding="utf-8"))
    model = RecognitionOutput.model_json_schema()
    assert set(skill["properties"]) == set(model["properties"])
    assert set(skill["required"]) <= set(model["properties"])
    assert skill["properties"]["nail_shape"]["enum"] == model["properties"]["nail_shape"]["enum"]


def test_non_finished_cannot_carry_class():
    assert "NON_FINISHED_HAS_CLASS" in validate(ok(), content_type="process")
    assert "NOT_CLEAR_HAS_CLASS" in validate(ok(), design_visibility="partial")
    assert validate(ok(nail_shape="未知", nail_length="未知",
                       review_reasons=[SHAPE_UNCERTAIN, LENGTH_UNCERTAIN]), content_type="process") == []


def test_no_visible_nail_rejected():
    issues = validate(ok(visible_nails=0))
    assert "NO_VISIBLE_NAIL" in issues


def test_single_nail_must_be_marked():
    issues = validate(ok(visible_nails=1))
    assert "SINGLE_NAIL_NOT_MARKED" in issues
    assert validate(ok(visible_nails=1, review_reasons=[SINGLE_NAIL])) == []


def test_mixed_evidence_cannot_be_single_class():
    assert "MIXED_WITH_SINGLE_CLASS" in validate(ok(review_reasons=[MIXED]))
    assert validate(ok(nail_shape="未知", review_reasons=[MIXED, SHAPE_UNCERTAIN])) == []


def test_shape_evidence_must_be_contour():
    issues = validate(ok(shape_evidence="颜色是粉色，款式很流行"))
    assert "SHAPE_EVIDENCE_NOT_CONTOUR" in issues
    assert "MISSING_SHAPE_EVIDENCE" in validate(ok(shape_evidence="   "))


def test_measurement_consistency():
    assert "MEASUREMENT_CONFLICT" in validate(ok(ratio=None, measurement_status="measured"))
    assert "MEASUREMENT_CONFLICT" in validate(ok(ratio=0.3, measurement_status="unavailable",
                                                review_reasons=[MEASUREMENT_UNAVAILABLE]))
    assert "MEASUREMENT_REASON_MISSING" in validate(ok(ratio=None, measurement_status="unavailable"))


def test_unknown_requires_reason():
    assert "UNKNOWN_SHAPE_WITHOUT_REASON" in validate(ok(nail_shape="未知"))
    assert "UNKNOWN_LENGTH_WITHOUT_REASON" in validate(ok(nail_length="未知"))


def test_length_ratio_working_thresholds():
    assert expected_length(0.2) == "短甲"
    assert expected_length(0.2001) == "中长甲"
    assert expected_length(0.5) == "中长甲"
    assert expected_length(0.51) == "长甲"
    assert expected_length(None) is None
    assert "LENGTH_RATIO_MISMATCH" in validate(ok(nail_length="长甲", ratio=0.3))


def test_run_record_validates_sha_and_strategy():
    run = RecognitionRun(run_id="r1", image_sha="a" * 64, model="qwen2.5vl:7b",
                         strategy_version="v3:abc123", skill_hash="abc123", status="review", output=ok())
    assert run.output.nail_shape == "方圆甲"
    with pytest.raises(ValidationError):
        RecognitionRun(run_id="r1", image_sha="short", model="m", strategy_version="v3",
                       skill_hash="h", status="success")
    with pytest.raises(ValidationError):
        RecognitionRun(run_id="r1", image_sha="a" * 64, model="m", strategy_version="v3",
                       skill_hash="h", status="unknown")


def test_normalized_is_stable():
    assert ok(review_reasons=[SHAPE_UNCERTAIN, SHAPE_UNCERTAIN, MIXED]).normalized()["review_reasons"] == sorted([MIXED, SHAPE_UNCERTAIN])


def test_finished_image_without_visible_nail_is_flagged():
    assert "FINISHED_WITHOUT_VISIBLE_NAIL" in validate(ok(visible_nails=0), content_type="finished")


def test_zero_visible_nail_cannot_claim_single_nail():
    issues = validate(ok(visible_nails=0, nail_shape="未知", nail_length="未知",
                         ratio=None, measurement_status="unavailable",
                         review_reasons=[SINGLE_NAIL, "SHAPE_UNCERTAIN", "LENGTH_UNCERTAIN",
                                         "MEASUREMENT_UNAVAILABLE"]))
    assert "SINGLE_NAIL_WITH_ZERO_VISIBLE" in issues
