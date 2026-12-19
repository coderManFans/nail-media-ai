"""采集访问链接：帖子链接落库、采集事件记录访问地址、API 暴露来源链接。"""
import json
import sqlite3
from types import SimpleNamespace

from nail_media.service.collection import sessions
from nail_media.task import collection_admin
from nail_media.tool.crawler import mediacrawler_import


def test_import_records_source_url_per_asset(tmp_path):
    source = tmp_path / "dump" / "dy" / "jsonl"
    media = tmp_path / "dump" / "dy" / "media" / "7712345678901234567"
    source.mkdir(parents=True)
    media.mkdir(parents=True)
    from PIL import Image
    Image.new("RGB", (240, 240), "pink").save(media / "001.jpeg")
    row = {"aweme_id": "7712345678901234567", "aweme_url": "https://www.douyin.com/video/7712345678901234567",
           "title": "圣诞美甲", "desc": "圣诞美甲", "aweme_type": "0",
           "source_keyword": "圣诞美甲", "create_time": 1}
    (source / "search_contents_1.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n")
    root = tmp_path / "lib"
    root.mkdir()
    task = {"id": "t1", "platform": "douyin", "_run_id": "r1", "keyword": "圣诞美甲"}
    report = mediacrawler_import.import_batch(tmp_path / "dump", root, 5, "douyin", task=task)
    assert report["images"] == 1
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        columns = {r[1] for r in db.execute("PRAGMA table_info(collection_asset_events)")}
        assert "source_url" in columns
        url = db.execute("SELECT source_url FROM collection_asset_events").fetchone()[0]
    assert url == "https://www.douyin.com/video/7712345678901234567"


def test_legacy_events_table_still_readable_without_source_url(tmp_path):
    """老库没有 source_url 列：查询要补 NULL，不能报错。"""
    from nail_media.repository import collection_provenance
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE collection_asset_events (
            run_id TEXT, task_id TEXT, platform TEXT, keyword TEXT, observed_sha TEXT,
            asset_sha TEXT, match_type TEXT, collected_at REAL, source_domain TEXT)""")
        db.execute("INSERT INTO collection_asset_events VALUES ('r','t','douyin','kw','a','a','original',1,'x')")
        result = collection_provenance.query(db, limit=5)
    assert result["total"] == 1 and result["items"][0]["source_url"] is None


def test_search_task_exposes_platform_search_url():
    task = {"id": "t", "platform": "douyin", "keyword": "冬季日系圣诞美甲", "mode": "search"}
    assert sessions.access_url(task) == "https://www.douyin.com/search/%E5%86%AC%E5%AD%A3%E6%97%A5%E7%B3%BB%E5%9C%A3%E8%AF%9E%E7%BE%8E%E7%94%B2"
    xhs = {"id": "t", "platform": "xiaohongshu", "keyword": "美甲", "mode": "search"}
    assert sessions.access_url(xhs) == "https://www.xiaohongshu.com/search_result?keyword=%E7%BE%8E%E7%94%B2"
    assert sessions.access_url({"platform": "baidu", "keyword": "美甲"}) is None


def test_detail_task_access_url_lists_posts():
    task = {"id": "t", "platform": "douyin", "mode": "live",
            "specified_ids": ["7712345678901234567", "7712345678901234568"]}
    assert sessions.access_url(task) == ("https://www.douyin.com/video/7712345678901234567\n"
                                        "https://www.douyin.com/video/7712345678901234568")
    xhs = {"id": "t", "platform": "xiaohongshu", "mode": "live", "specified_ids": ["68a1b2c3d4e5f6a7b8c9d0e1"]}
    assert sessions.access_url(xhs).startswith("https://www.xiaohongshu.com/explore/")


def test_collection_event_records_access_url(tmp_path, monkeypatch):
    root = tmp_path
    monkeypatch.setattr(collection_admin, "load_config",
                        lambda path: (root, [{"id": "t1", "platform": "douyin", "mode": "search",
                                              "keyword": "圣诞美甲", "enabled": True, "limit": 5,
                                              "interval_hours": 24}]))
    monkeypatch.setattr(collection_admin, "execute",
                        lambda task, configured_root: {"status": "empty_or_filtered", "errors": []})
    collection_admin._run_locked("t1", root)
    event = json.loads((root / "collection-history.jsonl").read_text().splitlines()[-1])
    assert event["access_url"] == "https://www.douyin.com/search/%E5%9C%A3%E8%AF%9E%E7%BE%8E%E7%94%B2"


def test_assets_api_returns_source_url(tmp_path, monkeypatch):
    """接口要能直接把"素材从哪来"给到界面。"""
    from fastapi.testclient import TestClient
    from nail_media.api.application import create_app

    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(tmp_path))
    root = tmp_path
    (root / "images").mkdir()
    from PIL import Image
    Image.new("RGB", (240, 240), "pink").save(root / "images" / "a.jpg")
    from nail_media.model.video_assets import sha256_file
    sha = sha256_file(root / "images" / "a.jpg")
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
                   (sha, "0", json.dumps({"path": str(root / "images" / "a.jpg"), "width": 240, "height": 240})))
        db.execute("CREATE TABLE collection_asset_events (run_id TEXT, task_id TEXT, platform TEXT,"
                   " keyword TEXT, observed_sha TEXT, asset_sha TEXT, match_type TEXT, collected_at REAL,"
                   " source_domain TEXT, kind TEXT DEFAULT 'image', source_url TEXT)")
        db.execute("INSERT INTO collection_asset_events VALUES ('r','t','douyin','圣诞美甲',?,?,?,?,?,?,?)",
                   (sha, sha, "original", 1.0, "www.douyin.com", "image",
                    "https://www.douyin.com/video/7712345678901234567"))
    items = TestClient(create_app()).get("/api/assets").json()["items"]
    assert items[0]["source_url"] == "https://www.douyin.com/video/7712345678901234567"
