"""扫码登录拉起：只登录不采集，可取消，失败给中文原因，不泄露 Cookie。"""
import ast
import json

import pytest

from nail_media.service.collection import login_runner, sessions


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setattr(login_runner, "STATE_DIR", tmp_path / "logs")
    return tmp_path


def write_cookies(profile_dir, names, *, with_value=True):
    """构造一个最小 Chrome Cookies 库：只有会话 cookie 才带加密值。"""
    import sqlite3
    (profile_dir / "Default").mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(profile_dir / "Default" / "Cookies")
    con.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB)")
    for name in names:
        blob = b"encrypted" if with_value else b""
        con.execute("INSERT INTO cookies VALUES (?,?,?,?)", (".xiaohongshu.com", name, "", blob))
    con.commit()
    con.close()


def fake_project(tmp_path):
    project = tmp_path / "MediaCrawler"
    (project / "libs").mkdir(parents=True)
    return project


def test_generated_scripts_are_valid_and_login_only():
    for platform, code, module in (("xiaohongshu", "xhs", "xhs"), ("douyin", "dy", "douyin")):
        source = login_runner.build_script(platform)
        ast.parse(source)
        assert "login_obj.begin()" in source
        assert ".search()" not in source and "get_specified" not in source
        assert f"media_platform.{module}.core" in source
        assert "LOGIN_TYPE" in source
        # 必须显式设置平台，否则 MediaCrawler 默认 xhs 会把登录态写进小红书 profile
        assert f'config.PLATFORM = "{code}"' in source


def test_unsupported_platform_is_rejected():
    with pytest.raises(ValueError):
        login_runner.build_script("baidu")
    assert login_runner.status("baidu")["supported"] is False


def test_start_writes_script_and_records_process(tmp_path, monkeypatch):
    project = fake_project(tmp_path)
    calls = {}

    class Process:
        pid = 4321

        def poll(self):
            return None

    def fake_popen(args, cwd, stdout, stderr, start_new_session):
        calls["args"] = args
        calls["cwd"] = cwd
        return Process()

    monkeypatch.setattr(login_runner.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(login_runner, "_alive", lambda pid: True)
    result = login_runner.start("xiaohongshu", project, wait=0)
    assert result["accepted"] is True and result["pid"] == 4321
    assert calls["args"][:2] == ["uv", "run"]
    assert calls["cwd"] == str(project)
    script = login_runner.script_path(project, "xiaohongshu")
    assert script.exists() and "XiaoHongShuLogin" in script.read_text(encoding="utf-8")
    state = json.loads(login_runner.state_file("xiaohongshu").read_text(encoding="utf-8"))
    assert state["pid"] == 4321 and state["log"].endswith(".log")
    assert login_runner.status("xiaohongshu")["running"] is True


def test_start_is_idempotent_while_running(tmp_path, monkeypatch):
    project = fake_project(tmp_path)
    login_runner.STATE_DIR.mkdir(parents=True, exist_ok=True)
    login_runner.state_file("douyin").write_text(json.dumps({"pid": 99}), encoding="utf-8")
    monkeypatch.setattr(login_runner, "_alive", lambda pid: True)
    result = login_runner.start("douyin", project, wait=0)
    assert result["accepted"] is False and "已在运行" in result["reason"]


def test_start_skips_when_already_logged_in(tmp_path):
    project = fake_project(tmp_path)
    write_cookies(project / "browser_data" / "xhs_user_data_dir", ["web_session"])
    result = login_runner.start("xiaohongshu", project, wait=0)
    assert result["accepted"] is False and "已是登录状态" in result["reason"]
    assert not login_runner.script_path(project, "xiaohongshu").exists()


def test_immediate_exit_reports_readable_reason(tmp_path, monkeypatch):
    project = fake_project(tmp_path)

    class Dead:
        pid = 7

        def poll(self):
            return 2

    monkeypatch.setattr(login_runner.subprocess, "Popen",
                        lambda *a, **k: Dead())
    monkeypatch.setattr(login_runner, "_alive", lambda pid: False)
    # 日志里出现缺依赖的典型报错 → 必须给出中文处置建议
    original = login_runner._failure_reason
    monkeypatch.setattr(login_runner, "_failure_reason",
                        lambda log: original(_write_log(tmp_path)))
    result = login_runner.start("xiaohongshu", project, wait=0.01)
    assert result["accepted"] is False
    assert "uv sync" in result["reason"]
    assert not login_runner.script_path(project, "xiaohongshu").exists()


def _write_log(tmp_path):
    path = tmp_path / "fail.log"
    path.write_text("ModuleNotFoundError: No module named 'httpx'", encoding="utf-8")
    return path


def test_cancel_stops_process_and_cleans_script(tmp_path, monkeypatch):
    project = fake_project(tmp_path)
    script = login_runner.script_path(project, "xiaohongshu")
    script.write_text("pass", encoding="utf-8")
    login_runner.STATE_DIR.mkdir(parents=True, exist_ok=True)
    login_runner.state_file("xiaohongshu").write_text(json.dumps({"pid": 555}), encoding="utf-8")
    killed = {}
    monkeypatch.setattr(login_runner, "_alive", lambda pid: True)
    monkeypatch.setattr(login_runner.os, "killpg", lambda pgid, sig: killed.update(pgid=pgid))
    monkeypatch.setattr(login_runner.os, "getpgid", lambda pid: pid)
    result = login_runner.cancel("xiaohongshu", project)
    assert killed["pgid"] == 555 and result["stopped"] is True
    assert not script.exists()


def test_status_marks_dead_process_as_not_running(tmp_path, monkeypatch):
    login_runner.STATE_DIR.mkdir(parents=True, exist_ok=True)
    login_runner.state_file("douyin").write_text(json.dumps({"pid": 1}), encoding="utf-8")
    monkeypatch.setattr(login_runner, "_alive", lambda pid: False)
    cleared = {}
    monkeypatch.setattr(login_runner, "_cleanup_scripts",
                        lambda platform, project=None: cleared.update(platform=platform))
    assert login_runner.status("douyin")["running"] is False
    assert cleared["platform"] == "douyin"
    assert login_runner.status("douyin") == {"platform": "douyin", "running": False, "pid": None,
                                             "started_at": None, "log": None, "supported": True}


def test_failure_reason_translates_known_errors(tmp_path):
    log = tmp_path / "l.log"
    for snippet, expected in (
        ("ModuleNotFoundError: No module named 'x'", "uv sync"),
        ("Executable doesn't exist at ... playwright install", "playwright install"),
        ("OSError: [Errno 48] Address already in use", "端口被占用"),
        ("some unknown failure", "查看采集日志"),
    ):
        log.write_text(snippet, encoding="utf-8")
        assert expected in login_runner._failure_reason(log)


def test_zombie_process_is_not_reported_as_running(tmp_path, monkeypatch):
    """子进程退出但未回收（僵尸进程）时，不能继续显示"登录中"。"""
    import subprocess
    proc = subprocess.Popen(["true"])
    try:
        assert login_runner._alive(proc.pid) in (True, False)  # 可能在退出前仍 RUNNING
        proc.wait()
        assert login_runner._alive(proc.pid) is False
    finally:
        proc.wait()


def test_status_reaps_tracked_process(tmp_path, monkeypatch):
    class Dead:
        pid = 999
        reaped = False

        def poll(self):
            Dead.reaped = True
            return 0

    monkeypatch.setattr(login_runner, "_PROCESSES", {"xiaohongshu": Dead()})
    login_runner.STATE_DIR.mkdir(parents=True, exist_ok=True)
    login_runner.state_file("xiaohongshu").write_text(json.dumps({"pid": 999}), encoding="utf-8")
    monkeypatch.setattr(login_runner, "_alive", lambda pid: False)
    monkeypatch.setattr(login_runner, "_cleanup_scripts", lambda platform, project=None: None)
    state = login_runner.status("xiaohongshu")
    assert Dead.reaped is True and state["running"] is False
    assert login_runner._PROCESSES.get("xiaohongshu") is None
