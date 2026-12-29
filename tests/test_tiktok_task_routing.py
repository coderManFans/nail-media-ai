"""TikTok 任务路由：关键词搜索 / 链接清单 / 未登录 / 风控，各自走不同的结果。"""
import json

import pytest

from nail_media.service.collection import sessions
from nail_media.task import orchestrator


@pytest.fixture
def root(tmp_path):
    (tmp_path / "images").mkdir()
    return tmp_path


def task(**extra):
    base = {"id": "tt", "platform": "tiktok", "keyword": "nail art", "limit": 5,
            "enabled": True, "input": "", "postprocess": []}
    return {**base, **extra}


def fake_browser(monkeypatch, result, called=None):
    from nail_media.tool.tiktok import tiktok_browser
    def search(keyword, limit, **kwargs):
        if called is not None:
            called.append((keyword, limit, kwargs))
        return result
    monkeypatch.setattr(tiktok_browser, "search", search)
    monkeypatch.setattr(tiktok_browser, "rows", lambda kw, ids: [{"platform": "tiktok",
                        "platform_id": pid, "keyword": kw,
                        "url": f"https://www.tiktok.com/@_/video/{pid}"} for pid in ids])


def test_login_state_is_checked_before_opening_a_browser(root, monkeypatch):
    monkeypatch.setattr(sessions, "require_login",
                        lambda *a, **k: (_ for _ in ()).throw(PermissionError("TikTok需要登录后才能采集")))
    called = []
    fake_browser(monkeypatch, {"status": "ok", "links": ["7106594312292453675"], "detail": ""}, called)
    result = orchestrator.execute(task(mode="search"), root)
    assert result["status"] == "blocked" and result["errors"] == ["login"]
    assert called == []                        # 未登录时绝不打开浏览器


def test_keyword_search_feeds_the_existing_download_pipeline(root, monkeypatch):
    monkeypatch.setattr(sessions, "require_login", lambda *a, **k: {"logged_in": True})
    called = []
    fake_browser(monkeypatch, {"status": "ok", "links": ["7106594312292453675"], "detail": ""}, called)
    seen = {}
    def run_batch(rows, root_, **kwargs):
        seen["rows"] = rows
        return {"posts": 1, "images": 3, "videos": 1, "failed": 0, "rejected": 0,
                "skipped_running": 0, "skipped_failed": 0, "errors": []}
    monkeypatch.setattr(orchestrator, "run_batch", run_batch)
    result = orchestrator.execute(task(mode="search"), root)
    assert result["status"] == "success"
    assert seen["rows"][0]["url"] == "https://www.tiktok.com/@_/video/7106594312292453675"
    assert called[0][0] == "nail art" and called[0][1] == 5
    assert called[0][2]["headless"] is False   # 默认可见浏览器（风控更低）


def test_risk_control_is_reported_as_a_verification_failure(root, monkeypatch):
    monkeypatch.setattr(sessions, "require_login", lambda *a, **k: {"logged_in": True})
    fake_browser(monkeypatch, {"status": "risk_control", "links": [], "detail": "please verify"})
    result = orchestrator.execute(task(mode="search"), root)
    assert result["status"] == "failed" and result["errors"] == ["verification"]


def test_no_results_is_not_a_failure(root, monkeypatch):
    monkeypatch.setattr(sessions, "require_login", lambda *a, **k: {"logged_in": True})
    fake_browser(monkeypatch, {"status": "empty", "links": [], "detail": ""})
    result = orchestrator.execute(task(mode="search"), root)
    assert result["status"] == "empty_or_filtered"


def test_link_list_mode_never_opens_the_platform(root, monkeypatch):
    manifest = root / "links.json"
    manifest.write_text(json.dumps([{"keyword": "nail art",
                                     "url": "https://www.tiktok.com/@a/video/7106594312292453675"}]))
    opened = []
    fake_browser(monkeypatch, {"status": "ok", "links": [], "detail": ""}, opened)
    monkeypatch.setattr(orchestrator, "run_batch", lambda rows, root_, **kw: {
        "posts": 1, "images": 0, "videos": 1, "failed": 0, "rejected": 0,
        "skipped_running": 0, "skipped_failed": 0, "errors": []})
    result = orchestrator.execute(task(input=str(manifest), mode=None, keyword="nail art"), root)
    assert result["status"] == "success"
    assert opened == []                        # 链接清单是离线路径


def test_link_list_entry_is_also_a_search_task_for_the_mode_helper():
    assert sessions.task_mode({"platform": "tiktok", "keyword": "nail art", "input": ""}) == "search"
    assert sessions.task_mode({"platform": "tiktok", "keyword": "nail art",
                               "input": "links.json"}) == "link_list"


def test_search_visit_url_is_recorded_for_the_history_dialog():
    url = sessions.access_url({"platform": "tiktok", "keyword": "nail art", "mode": "search"})
    assert url == "https://www.tiktok.com/search?q=nail%20art"


def test_shell_page_is_reported_as_a_verification_problem(root, monkeypatch):
    """空壳页面不能变成“没有新增素材”，否则风控会被伪装成正常空结果。"""
    monkeypatch.setattr(sessions, "require_login", lambda *a, **k: {"logged_in": True})
    fake_browser(monkeypatch, {"status": "unrendered", "links": [],
                               "detail": "搜索页没有渲染出结果（可能未登录或被风控）"})
    result = orchestrator.execute(task(mode="search"), root)
    assert result["status"] == "failed" and result["errors"] == ["verification"]
