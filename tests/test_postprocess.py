import json

from nail_media.task.postprocess import run

def test_disabled(tmp_path):
    assert run({"limit": 3}, tmp_path, factory=lambda *_: 1/0) == []

def test_order_and_failure(tmp_path):
    calls = []
    def factory(root, limit):
        assert limit == 20
        return [
            ("frames", lambda: calls.append("frames")),
            ("cluster", lambda: {"errors": ["bad image"]}),
            ("index", lambda: calls.append("index")),
        ]
    result = run({"limit": 30, "postprocess": ["index", "cluster", "frames"]}, tmp_path, factory=factory)
    assert calls == ["frames"]
    assert [(r["stage"], r["status"]) for r in result] == [("frames", "success"), ("cluster", "failed")]

def test_exception(tmp_path):
    result = run({"limit": 1, "postprocess": ["index"]}, tmp_path,
                 factory=lambda *_: [("index", lambda: 1/0)])
    assert result[0]["error"] == "ZeroDivisionError"


def test_failed_stage_keeps_why_it_failed(tmp_path):
    """阶段失败必须留下原因：只记 "failed" 等于把现场丢了（真实发生过）。"""
    from nail_media.task import postprocess
    def factory(root, limit):
        return [("primary_tags", lambda: {"processed": 1, "success": 0, "review": 0, "failed": 1,
                                          "errors": [{"image_sha": "a" * 64,
                                                      "error": "ValidationError",
                                                      "validation_errors": [
                                                          {"loc": ["style_evidence"],
                                                           "type": "too_long"}]}]})]
    results = postprocess.run({"limit": 5, "postprocess": ["primary_tags"]}, tmp_path,
                              factory=factory, run_id="r1")
    assert results[0]["status"] == "failed"
    detail = json.dumps(results[0], ensure_ascii=False)
    assert "ValidationError" in detail and "style_evidence" in detail
