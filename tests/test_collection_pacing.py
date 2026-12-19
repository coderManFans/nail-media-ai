"""采集节奏：冷却闸门与带节奏的入口脚本（不真跑爬虫）。"""
import time

import pytest

from nail_media.service.collection import paced_runner, pacing
from nail_media.tool.crawler import mediacrawler_runner as runner_module


def test_first_run_is_allowed(tmp_path):
    assert pacing.guard(tmp_path, "douyin", {"mode": "search"}) is None


def test_second_run_within_cooldown_is_blocked_with_a_readable_reason(tmp_path):
    now = time.time()
    pacing.note(tmp_path, "douyin", task_id="t1", now=now)
    blocked = pacing.guard(tmp_path, "douyin", {"mode": "search"})
    assert blocked["status"] == "blocked" and blocked["errors"] == ["cooldown"]
    assert "为避免风控" in blocked["detail"] and "分钟" in blocked["detail"]
    assert blocked["cooldown_seconds"] > 0


def test_cooldown_expires(tmp_path, monkeypatch):
    pacing.note(tmp_path, "douyin", now=time.time() - 3600)
    assert pacing.guard(tmp_path, "douyin", {"mode": "search"}) is None


def test_import_tasks_are_not_throttled(tmp_path):
    pacing.note(tmp_path, "douyin", now=time.time())
    assert pacing.guard(tmp_path, "douyin", {"mode": "import"}) is None
    assert pacing.guard(tmp_path, "douyin", {"mode": "link_list"}) is None


def test_task_can_waive_its_own_cooldown(tmp_path):
    pacing.note(tmp_path, "douyin", now=time.time())
    assert pacing.guard(tmp_path, "douyin", {"mode": "search", "cooldown_minutes": 0}) is None


def test_cooldown_window_is_configurable(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_COLLECTION_COOLDOWN_MINUTES", "0")
    pacing.note(tmp_path, "douyin", now=time.time())
    assert pacing.guard(tmp_path, "douyin", {"mode": "search"}) is None
    monkeypatch.setenv("NAIL_MEDIA_COLLECTION_COOLDOWN_MINUTES", "bad")
    assert pacing.cooldown_seconds() == pacing.DEFAULT_COOLDOWN_MINUTES * 60


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "MediaCrawler"
    root.mkdir()
    (root / "main.py").write_text("", encoding="utf-8")
    monkeypatch.setenv("NAIL_MEDIA_CRAWLER_PROJECT", str(root))
    return root


def test_paced_script_is_written_once_and_sets_the_sleep(project, tmp_path):
    calls = []

    def run(command, cwd, env, timeout, check):
        calls.append({"command": command, "env": env})
        return type("R", (), {"returncode": 0})()

    runner_module.search({"id": "t", "platform": "douyin", "keyword": "美甲", "limit": 5,
                          "sleep_seconds": 11}, tmp_path / "lib",
                         runner=run, importer=lambda *a, **k: {"posts": 1, "errors": []})
    script = tmp_path / "lib" / "collection-logs" / paced_runner.SCRIPT_NAME
    assert script.is_file()
    body = script.read_text(encoding="utf-8")
    assert paced_runner.SLEEP_ENV in body and "CRAWLER_MAX_SLEEP_SEC" in body
    assert "parse_cmd" in body and "CrawlerFactory" in body
    assert calls[0]["env"][paced_runner.SLEEP_ENV] == "11.0"
    assert calls[0]["command"][:3] == ["uv", "run", "python"]
    assert calls[0]["command"][3].endswith(paced_runner.SCRIPT_NAME)
    assert calls[0]["env"]["PYTHONPATH"] == str(project.resolve())
    assert not (project / paced_runner.SCRIPT_NAME).exists()   # 不污染 MediaCrawler 仓库


def test_sleep_is_clamped_to_a_sane_window(project, tmp_path):
    calls = []

    def run(command, cwd, env, timeout, check):
        calls.append(env[paced_runner.SLEEP_ENV])
        return type("R", (), {"returncode": 0})()

    for value, expected in ((0.2, "6.0"), (999, "60.0"), ("bad", "6.0")):
        runner_module.search({"id": "t", "platform": "douyin", "keyword": "美甲", "limit": 5,
                              "sleep_seconds": value}, tmp_path / "lib",
                             runner=run, importer=lambda *a, **k: {"posts": 1, "errors": []})
    # 小于 1 秒按 1 秒下限处理，大于 60 秒按 60 秒上限，非法值回落到默认 6 秒
    assert calls == ["1.0", "60.0", "6.0"]