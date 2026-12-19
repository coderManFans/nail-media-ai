"""按关键词发现：命令构造、平台映射、失败与空结果处理；不真跑爬虫。"""
import pytest

from nail_media.service.collection import sessions
from nail_media.tool.crawler import mediacrawler_runner as runner_module


class Result:
    returncode = 0


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "MediaCrawler"
    root.mkdir()
    (root / "main.py").write_text("", encoding="utf-8")
    monkeypatch.setenv("NAIL_MEDIA_CRAWLER_PROJECT", str(root))
    return root


def task(**over):
    return {"id": "t", "platform": "xiaohongshu", "keyword": "美甲", "limit": 5, **over}


def capture(calls, *, returncode=0):
    def run(command, cwd, env, timeout, check):
        calls.append({"command": command, "cwd": cwd, "timeout": timeout})
        return type("R", (), {"returncode": returncode})()
    return run


def test_search_command_uses_search_mode_and_keyword(project, tmp_path):
    calls = []
    report = runner_module.search(task(), tmp_path / "lib",
                                  runner=capture(calls),
                                  importer=lambda *a, **k: {"posts": 2, "errors": [], "images": 4})
    assert report["status"] == "success"
    command = calls[0]["command"]
    assert command[:3] == ["uv", "run", "python"]
    assert command[command.index("--platform") + 1] == "xhs"
    assert command[command.index("--type") + 1] == "search"
    assert command[command.index("--keywords") + 1] == "美甲"
    assert command[command.index("--crawler_max_notes_count") + 1] == "5"
    assert command[command.index("--get_media") + 1] == "true"
    assert calls[0]["cwd"] == project


def test_search_maps_douyin_platform_code(project, tmp_path):
    calls = []
    runner_module.search(task(platform="douyin", keyword="美甲视频"), tmp_path / "lib",
                         runner=capture(calls), importer=lambda *a, **k: {"posts": 0, "errors": []})
    assert calls[0]["command"][calls[0]["command"].index("--platform") + 1] == "dy"


def test_search_requires_keyword(project, tmp_path):
    with pytest.raises(ValueError):
        runner_module.search(task(keyword="   "), tmp_path / "lib", runner=capture([]))


def test_search_reports_unconfigured_project(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_CRAWLER_PROJECT", str(tmp_path / "missing"))
    report = runner_module.search(task(), tmp_path / "lib", runner=capture([]))
    assert report == {"status": "unconfigured", "errors": ["missing_mediacrawler"]}


def test_search_reports_platform_exit_failure(project, tmp_path):
    report = runner_module.search(task(), tmp_path / "lib",
                                  runner=capture([], returncode=2),
                                  importer=lambda *a, **k: {"posts": 9, "errors": []})
    assert report == {"status": "failed", "errors": ["mediacrawler_exit"]}


def test_search_passes_task_for_provenance(project, tmp_path):
    seen = {}

    def importer(directory, root, limit, platform, **kwargs):
        seen.update({"limit": limit, "platform": platform, **kwargs})
        return {"posts": 1, "errors": []}

    runner_module.search({**task(), "_run_id": "r1"}, tmp_path / "lib",
                         runner=capture([]), importer=importer)
    assert seen["platform"] == "xiaohongshu" and seen["limit"] == 5
    assert seen["task"]["_run_id"] == "r1"


def test_execute_dispatches_keyword_search(project, tmp_path, monkeypatch):
    from nail_media.task import orchestrator
    calls = []

    def fake_search(task, root):
        calls.append(("search", task.get("keyword")))
        return {"status": "success", "posts": 1, "errors": []}

    monkeypatch.setattr(sessions, "require_login", lambda *a, **k: {"logged_in": True})
    monkeypatch.setattr(orchestrator, "search", fake_search)
    monkeypatch.setattr(orchestrator, "collect", lambda *a, **k: calls.append(("detail", None)))
    report = orchestrator.execute({"id": "t", "platform": "xiaohongshu", "keyword": "美甲",
                                   "mode": "search", "limit": 5}, tmp_path / "lib")
    assert report["status"] == "success" and calls == [("search", "美甲")]


def test_social_platforms_default_to_a_visible_cdp_browser(project, tmp_path):
    """社交平台默认显示浏览器：MediaCrawler 的反检测依赖真浏览器 + CDP，
    无头模式反而更容易被风控认出来。"""
    calls = []
    runner_module.search(task(), tmp_path / "lib", runner=capture(calls),
                         importer=lambda *a, **k: {"posts": 1, "errors": []})
    assert calls[0]["command"][calls[0]["command"].index("--headless") + 1] == "false"


def test_task_can_force_headless_to_avoid_a_window(project, tmp_path):
    calls = []
    runner_module.search(task(show_browser=False), tmp_path / "lib", runner=capture(calls),
                         importer=lambda *a, **k: {"posts": 1, "errors": []})
    assert calls[0]["command"][calls[0]["command"].index("--headless") + 1] == "true"


def test_task_can_ask_for_a_visible_browser(project, tmp_path):
    calls = []
    runner_module.search(task(show_browser=True), tmp_path / "lib", runner=capture(calls),
                         importer=lambda *a, **k: {"posts": 1, "errors": []})
    command = calls[0]["command"]
    assert command[command.index("--headless") + 1] == "false"


def test_detail_uses_the_same_visible_default(project, tmp_path):
    calls = []
    runner_module.collect({"id": "t", "platform": "xiaohongshu", "limit": 2,
                           "specified_ids": ["68a1b2c3"]}, tmp_path / "lib",
                          runner=capture(calls), importer=lambda *a, **k: {"posts": 1, "errors": []})
    command = calls[0]["command"]
    assert command[command.index("--headless") + 1] == "false"
