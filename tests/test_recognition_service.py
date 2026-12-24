"""N06 服务编排测试：假分析器 + 临时库，真实模型不进入单测。"""
import sqlite3

import pytest

from nail_media.repository.recognition_runs import RecognitionRuns, RunExistsError
from nail_media.service.recognition import skill_loader
from nail_media.service.recognition.service import RecognitionService, RecognitionUnavailable

SHA = "b" * 64
PAYLOAD = {"nail_shape": "方圆甲", "nail_length": "中长甲",
           "shape_evidence": "前缘平直、两角圆润", "length_evidence": "游离缘约为甲床一半",
           "visible_nails": 3, "review_reasons": []}


class FakeAnalyzer:
    def __init__(self, payload=None, error=None):
        self.payload, self.error, self.calls = payload or PAYLOAD, error, []

    def __call__(self, path, *, prompt, schema, model, references=()):
        self.calls.append({"path": str(path), "prompt": prompt, "schema": schema,
                            "model": model, "references": list(references)})
        if self.error:
            raise self.error
        return self.payload


@pytest.fixture
def service(tmp_path):
    return RecognitionService(FakeAnalyzer(), tmp_path / "runs.sqlite3")


def test_success_run_is_persisted_with_skill_hash(service, tmp_path):
    result = service.run(SHA, tmp_path / "img.jpg")
    assert result.status == "success" and result.issues == []
    assert result.strategy_version.startswith("v3:")
    assert result.output["nail_shape"] == "方圆甲"
    rows = RecognitionRuns(service.runs.path).history(SHA)
    assert len(rows) == 1 and rows[0]["status"] == "success"
    assert rows[0]["skill_hash"] == result.skill_hash == skill_loader.load().hash


def test_prompt_and_schema_come_from_skill(service, tmp_path):
    service.run(SHA, tmp_path / "img.jpg")
    call = service.analyzer.calls[0]
    assert "IMAGE_0" in call["prompt"]
    assert "nail_shape" in call["schema"]["properties"]


def test_unknown_output_goes_to_review(service, tmp_path):
    service.analyzer.payload = {"nail_shape": "未知", "nail_length": "未知", "shape_evidence": "遮挡",
                                "length_evidence": "", "ratio": None, "visible_nails": 2,
                                "measurement_status": "unavailable",
                                "review_reasons": ["SHAPE_UNCERTAIN", "LENGTH_UNCERTAIN",
                                                   "MEASUREMENT_UNAVAILABLE"]}
    result = service.run(SHA, tmp_path / "img.jpg")
    assert result.status == "success"  # 未知本身合法，只要原因齐全
    service.analyzer.payload = {"nail_shape": "未知", "nail_length": "未知", "shape_evidence": "遮挡",
                                "length_evidence": "", "ratio": None, "visible_nails": 2,
                                "measurement_status": "unavailable", "review_reasons": []}
    result = service.run(SHA, tmp_path / "img.jpg")
    assert result.status == "review"
    assert "UNKNOWN_SHAPE_WITHOUT_REASON" in result.issues


def test_single_nail_forces_review(service, tmp_path):
    service.analyzer.payload = PAYLOAD | {"visible_nails": 1}
    result = service.run(SHA, tmp_path / "img.jpg")
    assert result.status == "review" and "SINGLE_NAIL" in result.issues


def test_non_finished_cannot_store_class(service, tmp_path):
    result = service.run(SHA, tmp_path / "img.jpg", content_type="process")
    assert result.status == "review" and "NON_FINISHED_HAS_CLASS" in result.issues


def test_analyzer_failure_is_recorded_not_silent(service, tmp_path):
    service.analyzer.error = TimeoutError("ollama timeout")
    result = service.run(SHA, tmp_path / "img.jpg")
    assert result.status == "failed"
    row = RecognitionRuns(service.runs.path).get(result.run_id)
    assert row["status"] == "failed" and "TimeoutError" in row["error"]
    assert row["output"] is None


def test_invalid_payload_fails_with_schema_issue(service, tmp_path):
    service.analyzer.payload = {"nail_shape": "梯形甲"}
    result = service.run(SHA, tmp_path / "img.jpg")
    assert result.status == "failed" and "SCHEMA_INVALID" in result.issues


def test_missing_skill_fails_loudly_without_fallback(tmp_path):
    service = RecognitionService(FakeAnalyzer(), tmp_path / "runs.sqlite3",
                                 skill_root=tmp_path / "absent")
    with pytest.raises(RecognitionUnavailable) as exc:
        service.run(SHA, tmp_path / "img.jpg")
    assert exc.value.code == "SKILL_UNAVAILABLE"
    assert service.analyzer.calls == []
    assert RecognitionRuns(service.runs.path).history(SHA) == []


def test_runs_are_append_only(tmp_path):
    runs = RecognitionRuns(tmp_path / "runs.sqlite3")
    record = {"run_id": "r1", "image_sha": SHA, "model": "m", "strategy_version": "v3:h",
              "skill_hash": "h", "status": "success", "output": {"a": 1}, "issues": []}
    runs.record(record)
    with pytest.raises(RunExistsError):
        runs.record(record)
    with pytest.raises(AttributeError):
        runs.delete("r1")
    assert runs.get("r1")["output"] == {"a": 1}
    assert len(runs.history(SHA)) == 1


def test_service_never_writes_image_tags(service, tmp_path):
    service.run(SHA, tmp_path / "img.jpg")
    db_path = service.runs.path
    with sqlite3.connect(db_path) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "image_tags" not in tables
    assert "recognition_runs" in tables
