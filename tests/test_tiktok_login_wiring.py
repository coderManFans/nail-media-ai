"""TikTok 登录入口：界面能起、能取消，且登录态判定只看 cookie 是否存在。"""
import sys

import pytest

from nail_media.service.collection import login_runner, sessions


def test_tiktok_login_is_supported_from_the_api(tmp_path, monkeypatch):
    assert login_runner.supported("tiktok")
    monkeypatch.setattr(sessions, "session_path", lambda platform, project=None: tmp_path / "profile")
    (tmp_path / "profile").mkdir()
    started = {}

    class FakePopen:
        def __init__(self, command, **kwargs):
            started["command"] = command
            self.pid = 4321

        def poll(self):
            return None

    monkeypatch.setattr(login_runner.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(login_runner, "STATE_DIR", tmp_path / "logs")
    result = login_runner.start("tiktok", wait=0)
    assert result["accepted"] is True
    # 走本仓库解释器 + 我们自己的登录模块，不依赖 MediaCrawler（它没有 TikTok）
    assert started["command"][:3] == [sys.executable, "-m", "nail_media.tool.tiktok.tiktok_login"]
    assert "--profile" in started["command"]
    login_runner._PROCESSES.pop("tiktok", None)


def test_login_is_not_restarted_when_a_session_already_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "session_present", lambda platform, project=None: (True, True))
    result = login_runner.start("tiktok", wait=0)
    assert result["accepted"] is False and "登录" in result["reason"]


def test_tiktok_login_does_not_need_a_mediacrawler_script(tmp_path, monkeypatch):
    """TikTok 没有 MediaCrawler 脚本：清理逻辑不能去删一个不存在的文件。"""
    login_runner._cleanup_scripts("tiktok", tmp_path)   # 不抛异常即可
