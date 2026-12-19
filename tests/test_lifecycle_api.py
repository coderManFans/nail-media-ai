"""Offline HTTP contract tests; no external collection or model calls."""
import pytest
from fastapi.testclient import TestClient
from nail_media.api.application import create_app
from nail_media.repository.task_runs import TaskRuns
from nail_media.repository.task_store import TaskStore
from nail_media.repository.processing_runs import ProcessingRuns
from nail_media.common.production_lock import production_lock
from nail_media.repository.scheduler_control import SchedulerControl
from nail_media.service.collection import login_runner
from nail_media.task import collection_admin
from nail_media.task.local_jobs import Jobs
from nail_media.task.scheduler_jobs import SchedulerJobs

ORIGIN={"Origin":"http://localhost:5173"}

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES","1")
    return TestClient(create_app(tmp_path))

@pytest.mark.parametrize("path,body",[
    ("/api/collection/scheduler/start",None),
    ("/api/collection/scheduler/stop",None),
    ("/api/collection/tasks/a/reset",None),
    ("/api/collection/runs/a/resume",None),
    ("/api/jobs/cancel",None),
])
def test_write_origin_guard(client,path,body):
    assert client.post(path,json=body).status_code==403
    assert client.post(path,json=body,headers={"Origin":"https://example.com"}).status_code==403

def test_disabled_writes(client,monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES")
    assert client.post("/api/collection/scheduler/stop",headers=ORIGIN).status_code==403

def test_scheduler_start_requires_platform_login(client,monkeypatch,tmp_path):
    """启动调度改为校验平台登录态：未登录的采集任务必须被拒绝并给出可读原因。"""
    tasks = [{"id": "xhs-1", "platform": "xiaohongshu", "enabled": True, "limit": 5}]
    monkeypatch.setattr(collection_admin, "read", lambda: {"tasks": tasks})
    monkeypatch.setenv("NAIL_MEDIA_CRAWLER_PROJECT", str(tmp_path / "MediaCrawler"))
    response = client.post("/api/collection/scheduler/start", headers=ORIGIN)
    assert response.status_code == 409
    assert "小红书" in response.json()["detail"] and "登录" in response.json()["detail"]

    session = tmp_path / "MediaCrawler" / "browser_data" / "xhs_user_data_dir" / "Default"
    session.mkdir(parents=True)
    import sqlite3
    con = sqlite3.connect(session / "Cookies")
    con.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB)")
    con.execute("INSERT INTO cookies VALUES (?,?,?,?)", (".xiaohongshu.com", "web_session", "", b"enc"))
    con.commit()
    con.close()
    monkeypatch.setattr(SchedulerJobs, "start", lambda self, authorized: {"accepted": True, "pid": 1})
    assert client.post("/api/collection/scheduler/start", headers=ORIGIN).status_code == 202


def test_platform_sessions_endpoint(client, monkeypatch, tmp_path):
    monkeypatch.setenv("NAIL_MEDIA_CRAWLER_PROJECT", str(tmp_path / "MediaCrawler"))
    monkeypatch.setattr(collection_admin, "read", lambda: {"tasks": [
        {"id": "t", "platform": "tiktok", "enabled": True, "input": "../runtime/links.json"}]})
    items = client.get("/api/collection/sessions").json()["items"]
    by_platform = {item["platform"]: item for item in items}
    assert by_platform["baidu"]["requires_login"] is False
    assert by_platform["xiaohongshu"]["requires_login"] is True
    assert by_platform["xiaohongshu"]["logged_in"] is False
    assert by_platform["tiktok"]["mode"] == "link_list" and by_platform["tiktok"]["logged_in"] is True

def test_scheduler_stop(client,tmp_path):
    control=SchedulerControl(tmp_path)
    control.set_enabled(True)
    response=client.post("/api/collection/scheduler/stop",headers=ORIGIN)
    assert response.status_code==200
    assert response.json()=={"enabled":False,"worker_active":False}

def test_scheduler_start_accepted(client,monkeypatch,tmp_path):
    monkeypatch.setattr(collection_admin, "read", lambda: {"tasks": []})
    monkeypatch.setattr(SchedulerJobs,"start",lambda self,authorized:{"accepted":authorized,"pid":123})
    response=client.post("/api/collection/scheduler/start",headers=ORIGIN)
    assert response.status_code==202
    assert response.json()["accepted"]

def test_history_detail_and_pagination(client,tmp_path):
    runs=TaskRuns(tmp_path)
    key=runs.start("a")
    runs.attempt(key,1,0,{"diagnostics":[{"code":"network"}]})
    runs.finish(key,"failed")
    ProcessingRuns(tmp_path).create(key,{"limit":1},["index"])
    runs.start("b")
    response=client.get("/api/collection/runs?task_id=a&limit=1")
    assert response.json()["total"]==1
    assert response.json()["items"][0]["id"]==key
    detail=client.get("/api/collection/runs/"+key).json()
    assert detail["attempts"][0]["payload"]["diagnostics"][0]["code"]=="network"
    assert detail["stages"][0]["stage"]=="index"
    assert client.get("/api/collection/runs?limit=0").status_code==422
    assert client.get("/api/collection/runs/missing").status_code==404

def test_reset_requires_lock_and_terminal_state(client,tmp_path,monkeypatch):
    monkeypatch.setattr(collection_admin,"read",lambda:{"tasks":[{"id":"a"}]})
    store=TaskStore(tmp_path/"collection-tasks.sqlite3")
    store.register([{"id":"a"}])
    store.claim("a")
    store.request_cancel("a")
    with production_lock(tmp_path):
        store.recover_exclusive()
        assert client.post("/api/collection/tasks/a/reset",headers=ORIGIN).status_code==409
    assert client.post("/api/collection/tasks/a/reset",headers=ORIGIN).status_code==200
    assert store.rows()[0]["status"]=="pending"
    assert client.post("/api/collection/tasks/a/reset",headers=ORIGIN).status_code==409

def test_resume_contract(client,tmp_path,monkeypatch):
    runs=TaskRuns(tmp_path)
    key=runs.start("a")
    url="/api/collection/runs/"+key+"/resume"
    assert client.post(url,headers=ORIGIN).status_code==409
    runs.finish(key,"failed")
    assert client.post(url,headers=ORIGIN).status_code==409
    ProcessingRuns(tmp_path).create(key,{"limit":1},["index"])
    calls=[]
    def start(self,kind,limit,authorized,task_id):
        calls.append((kind,task_id))
        return {"state":"running"}
    monkeypatch.setattr(Jobs,"start",start)
    assert client.post(url,headers=ORIGIN).status_code==202
    assert calls==[("processing_resume",key)]
    assert client.post("/api/collection/runs/missing/resume",headers=ORIGIN).status_code==404


def test_platform_login_endpoint_guards(client, monkeypatch, tmp_path):
    """扫码登录接口：需要本地写开关 + 已知平台；不支持自动登录的平台必须明确拒绝。"""
    monkeypatch.setenv("NAIL_MEDIA_CRAWLER_PROJECT", str(tmp_path / "MediaCrawler"))
    (tmp_path / "MediaCrawler").mkdir()
    assert client.post("/api/collection/sessions/weibo/login", headers=ORIGIN).status_code == 404
    assert client.post("/api/collection/sessions/baidu/login", headers=ORIGIN).status_code == 409
    # 缺少 Origin / 未开写开关 → 403，不允许从任意来源拉起浏览器
    assert client.post("/api/collection/sessions/xiaohongshu/login").status_code == 403

    started = {}
    monkeypatch.setattr(login_runner, "start",
                        lambda platform, project=None: started.update(platform=platform) or
                        {"accepted": True, "pid": 1, "log": "log", "started_at": 1.0})
    response = client.post("/api/collection/sessions/xiaohongshu/login", headers=ORIGIN)
    assert response.status_code == 202 and started["platform"] == "xiaohongshu"

    monkeypatch.setattr(login_runner, "cancel", lambda platform, project=None: {"stopped": True})
    assert client.delete("/api/collection/sessions/xiaohongshu/login", headers=ORIGIN).json()["stopped"] is True


def test_platform_sessions_reports_login_runner_state(client, monkeypatch, tmp_path):
    monkeypatch.setenv("NAIL_MEDIA_CRAWLER_PROJECT", str(tmp_path / "MediaCrawler"))
    monkeypatch.setattr(collection_admin, "read", lambda: {"tasks": []})
    monkeypatch.setattr(login_runner, "status",
                        lambda platform: {"running": platform == "douyin", "supported": platform in ("douyin", "xiaohongshu"),
                                          "started_at": 1.0, "pid": 2, "platform": platform})
    items = {item["platform"]: item for item in client.get("/api/collection/sessions").json()["items"]}
    assert items["douyin"]["login_running"] is True and items["douyin"]["login_supported"] is True
    assert items["xiaohongshu"]["login_running"] is False
    assert items["baidu"]["login_supported"] is False
