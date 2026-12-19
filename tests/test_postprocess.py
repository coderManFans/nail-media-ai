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
