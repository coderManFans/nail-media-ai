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
    assert "不是任务配置问题" in blocked["detail"] and "分钟" in blocked["detail"]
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

def test_repeated_empty_results_extend_the_cooldown(tmp_path):
    pacing.note(tmp_path, "douyin", now=time.time())
    assert pacing.effective_window(tmp_path, "douyin") == 15 * 60
    pacing.record_outcome(tmp_path, "douyin", "empty_or_filtered")
    assert pacing.effective_window(tmp_path, "douyin") == 30 * 60
    pacing.record_outcome(tmp_path, "douyin", "blocked")
    assert pacing.effective_window(tmp_path, "douyin") == 60 * 60
    # 封顶 240 分钟，不会无限翻倍把人锁死
    for _ in range(5):
        pacing.record_outcome(tmp_path, "douyin", "failed")
    assert pacing.effective_window(tmp_path, "douyin") == 240 * 60
    pacing.record_outcome(tmp_path, "douyin", "success")
    assert pacing.effective_window(tmp_path, "douyin") == 15 * 60


def test_escalated_cooldown_message_explains_itself(tmp_path):
    pacing.note(tmp_path, "douyin", now=time.time())
    pacing.record_outcome(tmp_path, "douyin", "empty_or_filtered")
    blocked = pacing.guard(tmp_path, "douyin", {"mode": "search"})
    assert "连续 1 次没抓到内容" in blocked["detail"]
    assert "不是任务配置问题" in blocked["detail"]


def test_paced_script_jitters_page_sleep_and_randomises_the_start(tmp_path):
    script = paced_runner.write_script(tmp_path)
    body = script.read_text(encoding="utf-8")
    assert "random.uniform" in body
    assert paced_runner.START_ENV in body and paced_runner.JITTER_ENV in body
    assert "config.MAX_CONCURRENCY_NUM = 1" in body
    compile(body, script.name, "exec")


def test_live_collection_does_not_retry_itself(tmp_path, monkeypatch):
    """实时采集失败后自动重试 = 连环请求，正是风控最敏感的行为。"""
    from nail_media.task import collection_admin

    root = tmp_path
    calls = []

    def fake_execute(task, configured_root):
        calls.append(1)
        return {"status": "empty_or_filtered", "errors": ["empty"]}

    monkeypatch.setattr(collection_admin, "execute", fake_execute)
    monkeypatch.setattr(collection_admin, "load_config",
                        lambda path: (root, [{"id": "t1", "platform": "douyin", "mode": "search",
                                              "enabled": True, "limit": 5, "interval_hours": 24}]))
    exit_code = collection_admin._run_locked("t1", root)
    assert exit_code == 0                       # 空结果不算错误，只是没素材
    assert len(calls) == 1                      # 只请求了平台一次，没有连环重试
    assert pacing.strikes(root, "douyin") == 1  # 失败一次就把冷却翻倍


def test_daily_cap_blocks_after_enough_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_COLLECTION_DAILY_CAP", "2")
    monkeypatch.setenv("NAIL_MEDIA_COLLECTION_COOLDOWN_MINUTES", "0")
    now = time.time()
    pacing.note(tmp_path, "douyin", now=now)
    pacing.note(tmp_path, "douyin", now=now + 1)
    blocked = pacing.guard(tmp_path, "douyin", {"mode": "search"})
    assert blocked["errors"] == ["daily_cap"] and blocked["runs_today"] == 2
    assert "每日上限" in blocked["detail"]
    # 24 小时窗口外的旧记录不再计数
    assert len(pacing.recent_runs(tmp_path, "douyin", now=now + 25 * 3600)) == 0


def test_daily_cap_does_not_apply_to_local_imports(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_COLLECTION_DAILY_CAP", "1")
    monkeypatch.setenv("NAIL_MEDIA_COLLECTION_COOLDOWN_MINUTES", "0")
    pacing.note(tmp_path, "douyin", now=time.time())
    assert pacing.guard(tmp_path, "douyin", {"mode": "import"}) is None


def test_cooldown_block_is_not_a_failed_job(tmp_path, monkeypatch):
    """冷却拦下不等于作业失败：退出码应为 0，界面不该显示“执行失败”。"""
    import json
    from nail_media.task import collection_admin
    from nail_media.service.collection import pacing

    config = tmp_path / "collection.json"
    config.write_text(json.dumps({"root": str(tmp_path / "library"),
                                  "tasks": [{"id": "t1", "name": "x", "platform": "tiktok",
                                             "keyword": "nail art", "limit": 3, "enabled": True,
                                             "cooldown_minutes": 30}]}), encoding="utf-8")
    (tmp_path / "library").mkdir()
    monkeypatch.setattr(collection_admin, "CONFIG", config)
    monkeypatch.setattr(pacing, "guard", lambda root, platform, task: {
        "status": "blocked", "errors": ["cooldown"], "cooldown_seconds": 600,
        "detail": "距上次采集太近"})
    assert collection_admin.run("t1", tmp_path / "library") == 0
