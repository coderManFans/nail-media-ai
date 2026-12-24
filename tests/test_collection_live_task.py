"""实时采集任务：新增/校验/执行前置条件，与"本地导入""链接清单"互斥。"""
import json

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.service.collection import login_runner, sessions
from nail_media.task import collection_admin
from nail_media.task.orchestrator import execute

ORIGIN = {"Origin": "http://localhost:5173"}
ROOT = ["runtime/media-library"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    config = tmp_path / "collection.json"
    config.write_text(json.dumps({"root": str(tmp_path / "library"), "tasks": []}), encoding="utf-8")
    monkeypatch.setattr(collection_admin, "CONFIG", config)
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    # 本机可能真有一个采集任务在跑（会占用生产锁），测试必须用独立的临时根目录
    (tmp_path / "library").mkdir()
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(tmp_path / "library"))
    monkeypatch.setattr(login_runner, "status",
                        lambda platform: {"running": False, "supported": False, "pid": None,
                                          "started_at": None, "log": None, "platform": platform})
    return TestClient(create_app())


def create(client, **body):
    payload = {"name": "小红书实时", "platform": "xiaohongshu", "limit": 5, **body}
    return client.post("/api/collection/tasks", json=payload, headers=ORIGIN)


def read_tasks():
    return collection_admin.read()["tasks"]


def test_live_task_is_saved_as_detail_with_ids(client):
    response = create(client, specified_ids=["68a1b2c3", "68a1b2c4"], input="")
    assert response.status_code == 200
    task = read_tasks()[0]
    assert task["mode"] == "detail" and task["specified_ids"] == ["68a1b2c3", "68a1b2c4"]
    assert task["input"] == "" and "project" not in task
    # 任务模式决定"是否需要登录"：实时采集必须登录
    assert sessions.task_mode(task) == "live"


def test_live_and_import_are_mutually_exclusive(client):
    response = create(client, specified_ids=["68a1b2c3"], input="../MediaCrawler/data/xhs")
    assert response.status_code == 200
    task = read_tasks()[0]
    assert task["mode"] == "detail" and task["input"] == ""


def test_missing_configuration_is_rejected(client):
    assert create(client, input="").status_code == 422
    assert create(client, input="", specified_ids=["a", "b"], limit=1).status_code == 422
    assert client.post("/api/collection/tasks", json={"name": "百度", "platform": "baidu"},
                       headers=ORIGIN).status_code == 422


def test_live_task_can_be_edited_while_keeping_ids(client):
    task_id = create(client, specified_ids=["68a1b2c3"]).json()[0]["id"]
    response = client.put(f"/api/collection/tasks/{task_id}",
                          json={"name": "改名", "platform": "xiaohongshu",
                                "specified_ids": ["68a1b2c3", "68a1b2c5"], "limit": 5}, headers=ORIGIN)
    assert response.status_code == 200
    task = read_tasks()[0]
    assert task["name"] == "改名" and len(task["specified_ids"]) == 2


def test_live_task_cannot_be_switched_back_to_import(client):
    task_id = create(client, specified_ids=["68a1b2c3"]).json()[0]["id"]
    response = client.put(f"/api/collection/tasks/{task_id}",
                          json={"name": "小红书实时", "platform": "xiaohongshu",
                                "input": "../MediaCrawler/data/xhs", "limit": 5}, headers=ORIGIN)
    assert response.status_code == 422
    assert "链接或 ID" in response.json()["detail"]


def test_login_is_required_before_executing_a_live_task(client, monkeypatch):
    monkeypatch.setattr(sessions, "session_present", lambda platform, project=None: (False, True))
    task_id = create(client, specified_ids=["68a1b2c3"]).json()[0]["id"]
    response = client.post("/api/jobs", json={"kind": "collection", "task_id": task_id}, headers=ORIGIN)
    assert response.status_code == 409
    assert "登录" in response.json()["detail"]


def test_execute_blocks_live_task_without_login(tmp_path, monkeypatch):
    """CLI/调度器路径同样受登录态约束，不会偷偷采集。"""
    monkeypatch.setenv("NAIL_MEDIA_CRAWLER_PROJECT", str(tmp_path / "MediaCrawler"))
    (tmp_path / "MediaCrawler").mkdir()
    task = {"id": "t", "platform": "xiaohongshu", "mode": "detail",
            "specified_ids": ["68a1b2c3"], "limit": 5}
    report = execute(task, tmp_path / "library")
    assert report["status"] == "blocked" and report["errors"] == ["login"]
    assert "登录" in report["detail"]


def test_keyword_discovery_task_is_saved_as_search_mode(client):
    """按关键词发现：小红书/抖音填关键词即走 MediaCrawler search 模式。"""
    response = create(client, keyword="美甲", input="", specified_ids=[])
    assert response.status_code == 200
    task = read_tasks()[0]
    assert task["mode"] == "search" and task["keyword"] == "美甲" and "input" not in task or task["input"] == ""
    assert sessions.task_mode(task) == "search"
    # search 模式同样需要登录（不是免登录模式）
    assert "search" not in sessions.LOGIN_FREE_MODES


def test_keyword_and_import_directory_are_exclusive(client):
    response = create(client, keyword="美甲", input="../MediaCrawler/data/xhs")
    assert response.status_code == 422
    assert "不能同时填写" in response.json()["detail"]


def test_keyword_search_task_requires_login_before_execution(client, monkeypatch):
    monkeypatch.setattr(sessions, "session_present", lambda platform, project=None: (False, True))
    task_id = create(client, keyword="美甲", input="", specified_ids=[]).json()[0]["id"]
    response = client.post("/api/jobs", json={"kind": "collection", "task_id": task_id}, headers=ORIGIN)
    assert response.status_code == 409 and "登录" in response.json()["detail"]


def test_new_task_defaults_include_video_frames(client):
    """抖音关键词发现会下视频：默认就把抽帧打开，否则没有可打标的图片。"""
    response = client.post("/api/collection/tasks", json={
        "name": "抖音美甲", "platform": "douyin", "keyword": "美甲", "limit": 5}, headers=ORIGIN)
    assert response.status_code == 200
    task = read_tasks()[0]
    assert task["mode"] == "search"
    assert task["postprocess"] == ["frames", "cluster", "primary_tags"]


def test_tiktok_task_without_keyword_is_rejected(client):
    """TikTok 两条路径都需要关键词：缺关键词的任务必须在保存时就被拒绝。"""
    response = create(client, name='TikTok 美甲', platform='tiktok', keyword='', input='')
    assert response.status_code == 422
    assert '关键词' in response.json()['detail']
    assert read_tasks() == []           # 拒绝时不能留下半配置任务


def test_tiktok_keyword_only_task_becomes_live_search(client):
    """关键词 + 无清单 = TikTok 实时关键词搜索（真实浏览器）。"""
    response = create(client, name='TikTok 美甲', platform='tiktok', keyword='nail art', input='')
    assert response.status_code == 200
    task = read_tasks()[0]
    assert task['mode'] == 'search' and task['input'] == ''
    assert sessions.task_mode(task) == 'search'       # 实时搜索，需要登录


def test_tiktok_task_with_link_list_is_accepted(client):
    response = create(client, name='TikTok 美甲', platform='tiktok', keyword='nail art',
                      input='../runtime/links.json')
    assert response.status_code == 200
    task = read_tasks()[0]
    assert task['keyword'] == 'nail art' and task['input'].endswith('links.json')
    assert sessions.task_mode(task) == 'link_list'    # 链接清单模式不需要登录
