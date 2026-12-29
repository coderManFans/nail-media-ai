"""REC-BR-005：参考图是有序多模态输入；模型不支持多图时必须降级为文字规则并记录原因。"""
import pytest

from nail_media.repository.recognition_runs import RecognitionRuns
from nail_media.service.recognition import capabilities
from nail_media.service.recognition.service import RecognitionService

SHA = "d" * 64
PAYLOAD = {"nail_shape": "方圆甲", "nail_length": "中长甲",
           "shape_evidence": "前缘平直、两角圆润", "length_evidence": "游离缘约为甲床一半",
           "visible_nails": 3, "review_reasons": []}


class Recorder:
    def __init__(self, payload=None):
        self.payload = dict(payload or PAYLOAD)
        self.calls = []

    def __call__(self, path, *, prompt, schema, model, references=()):
        self.calls.append({"prompt": prompt, "references": list(references)})
        return dict(self.payload)


def build(tmp_path, analyzer):
    return RecognitionService(analyzer, tmp_path / "runs.sqlite3")


def test_supported_model_receives_the_references(tmp_path, monkeypatch):
    monkeypatch.setenv(capabilities.ENV, "test-vl:1b")
    analyzer = Recorder()
    service = build(tmp_path, analyzer)
    refs = [tmp_path / "ref-a.jpg", tmp_path / "ref-b.jpg"]
    service.run(SHA, tmp_path / "img.jpg", model="test-vl:1b", references=refs)
    assert analyzer.calls[0]["references"] == refs
    assert "参考图不可用" not in analyzer.calls[0]["prompt"]


def test_unsupported_model_degrades_to_text_rules_and_records_why(tmp_path, monkeypatch):
    monkeypatch.setenv(capabilities.ENV, "test-vl:1b")
    analyzer = Recorder()
    service = build(tmp_path, analyzer)
    refs = [tmp_path / "ref-a.jpg"]
    service.run(SHA, tmp_path / "img.jpg", model="text-only:7b", references=refs)
    call = analyzer.calls[0]
    assert call["references"] == []                       # 参考图没有发出去
    assert "参考图不可用（降级）" in call["prompt"]          # 明确告诉模型只按文字规则
    flags = RecognitionRuns(service.runs.path).history(SHA)[0]["flags"]
    assert "MULTI_IMAGE_UNSUPPORTED" in flags


def test_no_references_means_no_degradation_flag(tmp_path, monkeypatch):
    monkeypatch.setenv(capabilities.ENV, "test-vl:1b")
    service = build(tmp_path, Recorder())
    service.run(SHA, tmp_path / "img.jpg", model="text-only:7b")
    flags = RecognitionRuns(service.runs.path).history(SHA)[0]["flags"]
    assert not any(flag.startswith("MULTI_IMAGE") for flag in flags)   # 没有参考图就不存在降级


def test_reference_count_is_capped(tmp_path, monkeypatch):
    monkeypatch.setenv(capabilities.ENV, "test-vl:1b")
    analyzer = Recorder()
    build(tmp_path, analyzer).run(SHA, tmp_path / "img.jpg", model="test-vl:1b",
                                  references=[tmp_path / f"r{i}.jpg" for i in range(9)])
    assert len(analyzer.calls[0]["references"]) == capabilities.MAX_REFERENCE_IMAGES


def test_default_registry_rejects_unknown_models(monkeypatch):
    monkeypatch.delenv(capabilities.ENV, raising=False)
    assert capabilities.supports_multi_image("qwen2.5vl:7b") is True
    assert capabilities.supports_multi_image("some-random:1b") is False
    assert capabilities.degradation_reason("some-random:1b", ["x"]) == "MULTI_IMAGE_UNSUPPORTED"
    assert capabilities.degradation_reason("some-random:1b", []) is None


def test_probe_refuses_a_single_image():
    with pytest.raises(ValueError):
        capabilities.probe("qwen2.5vl:7b", images=["only-one.jpg"])
