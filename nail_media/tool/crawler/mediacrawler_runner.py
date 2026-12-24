"""Run an explicitly configured MediaCrawler detail job in its own uv environment."""
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from nail_media.service.collection import paced_runner, pacing, sessions
from nail_media.tool.crawler.mediacrawler_import import import_batch


def collect(task, root, *, runner=subprocess.run, importer=import_batch):
    # UI 建的任务不带路径：统一用 MediaCrawler 项目目录解析（参数 > 环境变量 > 仓库兄弟目录）
    project = sessions.project_dir(task.get("project"))
    if not (project / "main.py").is_file():
        return {"status":"unconfigured","errors":["missing_mediacrawler"]}
    platform = task["platform"]
    ids = task.get("specified_ids")
    if not isinstance(ids,list) or not 1 <= len(ids) <= task["limit"]:
        raise ValueError("Invalid detail list")
    if any(not isinstance(x,str) or not x.strip() or "," in x for x in ids):
        raise ValueError("Invalid detail identifier")
    root = Path(root).resolve()
    root.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix="mc-",dir=root) as directory:
        command, env = _command(task, project, platform, "detail", directory, root)
        command += ["--specified_id", ",".join(ids)]
        _record_run(root, platform, task)
        result = runner(command,cwd=project,env=env,timeout=900,check=False)
        if result.returncode:
            return {"status":"failed","errors":["mediacrawler_exit"]}
        return _import(directory, root, task, platform, importer)


PLATFORM_CODES = {"xiaohongshu": "xhs", "douyin": "dy"}
SOCIAL_PLATFORMS = frozenset(PLATFORM_CODES)


def _record_run(root, platform, task):
    """真正发请求之前记一笔：失败也算用掉冷却窗口，避免连着抢跑。"""
    pacing.note(root, platform, task_id=task.get("id"))


def _visible(task, platform):
    """要不要把浏览器显示出来。

    社交平台（小红书/抖音）默认显示：MediaCrawler 的反检测依赖真浏览器 + CDP，
    无头模式反而更容易被判成机器人。任务显式设置 show_browser 时以任务为准。
    """
    explicit = task.get("show_browser")
    if explicit is None:
        return platform in SOCIAL_PLATFORMS
    return bool(explicit)


def _sleep(task):
    try:
        value = float(task.get("sleep_seconds") or 0) or paced_runner.DEFAULT_SLEEP
    except (TypeError, ValueError):
        value = paced_runner.DEFAULT_SLEEP
    return max(1.0, min(60.0, value))


def _command(task, project, platform, mode, directory, root):
    """走带节奏控制的入口脚本，翻页间隔按任务设置（默认 6 秒）。"""
    flags = _base_command(task, platform, mode, directory)
    return paced_runner.command(root, project, flags, sleep=_sleep(task))


def _base_command(task, platform, mode, directory):
    return ["--platform", PLATFORM_CODES[platform],
            "--lt", "qrcode", "--type", mode,
            "--crawler_max_notes_count", str(task["limit"]),
            "--max_concurrency_num", "1", "--get_comment", "false",
            "--get_sub_comment", "false", "--get_media", "true",
            "--save_data_option", "jsonl", "--save_data_path", str(directory),
            "--headless", "false" if _visible(task, platform) else "true"]


def _import(directory, root, task, platform, importer):
    report = importer(directory, root, task["limit"], platform,
                      **({"task": task} if task.get("_run_id") else {}))
    return {**report, "status": "partial" if report["errors"] else
            ("success" if report["posts"] else "empty_or_filtered")}


def search(task, root, *, runner=subprocess.run, importer=import_batch):
    """按关键词发现内容（MediaCrawler search 模式）：搜索 + 下载图片 + 导入。

    注意：小红书搜索按"页"返回，单页 20 条，上游会把 max_notes_count 抬到 20，
    因此抓取条数与导入条数可能不同——导入仍受任务 limit 限制。
    """
    project = sessions.project_dir(task.get("project"))
    if not (project / "main.py").is_file():
        return {"status": "unconfigured", "errors": ["missing_mediacrawler"]}
    keywords = str(task.get("keyword") or "").strip()
    if not keywords:
        raise ValueError("Missing search keyword")
    platform = task["platform"]
    if platform not in PLATFORM_CODES:
        raise ValueError("Unsupported search platform")
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="mc-search-", dir=root) as directory:
        command, env = _command(task, project, platform, "search", directory, root)
        command += ["--keywords", keywords, "--start", "1"]
        _record_run(root, platform, task)
        result = runner(command, cwd=project, env=env, timeout=1800, check=False)
        if result.returncode:
            return {"status": "failed", "errors": ["mediacrawler_exit"]}
        return _import(directory, root, task, platform, importer)


def _env():
    env = os.environ.copy()
    env.pop("VIRTUAL_ENV", None)
    return env
