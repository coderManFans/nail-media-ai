"""TASK-BR-004 补充：加工失败不丢素材，恢复不重新采集。"""
import json
from pathlib import Path

from nail_media.repository.processing_runs import ProcessingRuns
from nail_media.task import postprocess


def test_failed_processing_keeps_collected_assets(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    (images / "a.jpg").write_bytes(b"collected")
    (tmp_path / "catalog.sqlite3").write_bytes(b"db")
    results = postprocess.run({"limit": 5, "postprocess": ["cluster"]}, tmp_path,
                              factory=lambda root, limit: [("cluster", lambda: (_ for _ in ()).throw(RuntimeError("down")))],
                              run_id="r1")
    assert results[0]["status"] == "failed"
    assert (images / "a.jpg").read_bytes() == b"collected"
    assert (tmp_path / "catalog.sqlite3").exists()


def test_resume_never_touches_the_collection_path(tmp_path, monkeypatch):
    """恢复只跑加工：任何采集入口被调用都算违规。"""
    calls = []
    for name in ("collect", "search", "run_icrawler_task"):
        monkeypatch.setattr(f"nail_media.task.orchestrator.{name}",
                            lambda *a, **k: calls.append(name), raising=False)
    postprocess.run({"limit": 5, "postprocess": ["index"]}, tmp_path,
                    factory=lambda root, limit: [("index", lambda: {"failed": 1})], run_id="r2")
    postprocess.resume(tmp_path, "r2", factory=lambda root, limit: [("index", lambda: {"ok": 1})])
    assert calls == []
    assert {row["stage"]: row["status"] for row in ProcessingRuns(tmp_path).rows("r2")} == {"index": "success"}
