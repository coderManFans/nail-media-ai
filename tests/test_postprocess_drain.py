"""采集后的打标阶段要把欠的标签一次做完，不让用户反复点"补打标签"。"""
import json
import sqlite3

import pytest

from nail_media.task import postprocess


def make_root(tmp_path, *, assets, tagged, representatives):
    root = tmp_path / "library"
    (root / "images").mkdir(parents=True)
    con = sqlite3.connect(root / "catalog.sqlite3")
    con.executescript("""
        CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT);
        CREATE TABLE image_tags (image_sha TEXT, model TEXT, version TEXT, status TEXT,
                                 payload TEXT, updated_at TEXT,
                                 PRIMARY KEY(image_sha,model,version));
        CREATE TABLE image_clusters (cluster_id TEXT PRIMARY KEY, representative_sha TEXT, version TEXT);
    """)
    for sha in assets:
        con.execute("INSERT INTO crawler_assets VALUES (?,?,?)", (sha, None, json.dumps({"path": f"images/{sha}.jpg"})))
    for sha in tagged:
        con.execute("INSERT INTO image_tags VALUES (?,?,?,?,?,?)",
                    (sha, "qwen2.5vl:7b", "v2", "success", "{}", "2026-12-19 20:00:00"))
    for index, sha in enumerate(representatives):
        con.execute("INSERT INTO image_clusters VALUES (?,?,?)", (f"c{index}", sha, "v1"))
    con.commit()
    con.close()
    return root


def test_pending_counts_every_untagged_asset(tmp_path):
    """报表要如实：没进聚类的图在界面上也是"没标签"，不能漏报。"""
    untagged = "c" * 64
    duplicate = "d" * 64
    root = make_root(tmp_path, assets=[untagged, duplicate], tagged=[],
                     representatives=[untagged])
    assert postprocess.pending_tag_count(root) == 2


def test_drain_limit_covers_the_whole_backlog(tmp_path):
    assets = [f"{i:064x}" for i in range(1, 31)]
    root = make_root(tmp_path, assets=assets, tagged=[], representatives=assets)
    assert postprocess.pending_tag_count(root) == 30
    # 任务只采了 5 条，也照样把 30 张待打标全部排空
    assert postprocess.drain_limit(root, 5) == 30


def test_drain_limit_never_drops_below_the_original_behaviour(tmp_path):
    root = make_root(tmp_path, assets=["a" * 64], tagged=["a" * 64], representatives=["a" * 64])
    assert postprocess.pending_tag_count(root) == 0
    assert postprocess.drain_limit(root, 10) == 10


def test_drain_limit_is_capped(tmp_path, monkeypatch):
    assets = [f"{i:064x}" for i in range(1, 4)]
    root = make_root(tmp_path, assets=assets, tagged=[], representatives=assets)
    monkeypatch.setattr(postprocess, "TAG_DRAIN_CAP", 2)
    assert postprocess.drain_limit(root, 5) == 2      # 有终归上限，避免单轮跑几个小时


def test_primary_tags_stage_drains_and_retries_failures(tmp_path, monkeypatch):
    assets = [f"{i:064x}" for i in range(1, 13)]
    root = make_root(tmp_path, assets=assets, tagged=[], representatives=assets)
    captured = {}
    from nail_media.service.tagging import tag_pipeline

    def fake_run(path, **kwargs):
        captured.update(kwargs)
        return {"processed": 0, "success": 0, "review": 0, "failed": 0, "errors": []}

    monkeypatch.setattr(tag_pipeline, "run", fake_run)
    steps = dict(postprocess.stages(root, 3))
    steps["primary_tags"]()
    assert captured["limit"] == 12          # 全部待打标，而不是 min(20, 3)
    assert captured["representatives_only"] is True
    assert captured["retry_failed"] is True


def test_tagging_pulls_in_clustering_automatically(tmp_path):
    """只勾了 AI 标签也要自动补聚类，否则代表图过滤会让打标空转。"""
    assert postprocess.with_prerequisites(["primary_tags"]) == ["cluster", "primary_tags"]
    assert postprocess.with_prerequisites(["primary_tags", "index"]) == \
        ["cluster", "primary_tags", "index"]
    assert postprocess.with_prerequisites(["cluster", "primary_tags"]) == ["cluster", "primary_tags"]
    assert postprocess.with_prerequisites([]) == []


def test_run_adds_cluster_when_only_tagging_is_selected(tmp_path, monkeypatch):
    calls = []

    def fake_factory(root, limit):
        return [("cluster", lambda: calls.append("cluster") or {}),
                ("primary_tags", lambda: calls.append("tags") or {})]

    postprocess.run({"postprocess": ["primary_tags"], "limit": 5}, tmp_path / "library",
                    factory=fake_factory)
    assert calls == ["cluster", "tags"]


def test_partial_collection_still_processes_new_assets(tmp_path, monkeypatch):
    """个别素材失败（partial）也要跑加工，否则新素材永远没标签。"""
    import json as _json
    from nail_media.task import collection_admin

    root = tmp_path / "library"
    root.mkdir()
    config = tmp_path / "collection.json"
    config.write_text(_json.dumps({"root": "library", "tasks": [
        {"id": "t1", "platform": "baidu", "enabled": True, "limit": 5, "interval_hours": 24,
         "postprocess": ["primary_tags"], "keyword": "美甲"}]}), encoding="utf-8")
    monkeypatch.setattr(collection_admin, "CONFIG", config)
    monkeypatch.setattr(collection_admin, "production_lock",
                        lambda path, fd=None: __import__("contextlib").nullcontext())
    monkeypatch.setattr(collection_admin, "diagnose", lambda report: [])

    calls = []
    monkeypatch.setattr(collection_admin, "execute", lambda task, _root: {
        "status": "partial", "errors": ["some 403"], "posts": 3, "images": 4, "videos": 0})
    monkeypatch.setattr(collection_admin, "TaskRuns", lambda _root: type("R", (), {
        "start": lambda self, *a, **k: "run-1",
        "recover_exclusive": lambda self: None,
        "attempt": lambda self, *a, **k: None,
        "finish": lambda self, *a, **k: None})())
    import nail_media.task.postprocess as post
    monkeypatch.setattr(post, "run", lambda task, _root, run_id=None: calls.append(task["id"]) or [])

    collection_admin.run("t1", root)
    assert calls == ["t1"]
