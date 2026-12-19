"""Run an explicitly configured MediaCrawler detail job in its own uv environment."""
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from nail_media.service.collection import sessions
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
    env = _env()
    root = Path(root).resolve()
    root.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix="mc-",dir=root) as directory:
        command = _base_command(task, platform, "detail", directory) + [
            "--specified_id", ",".join(ids)]
        result = runner(command,cwd=project,env=env,timeout=900,check=False)
        if result.returncode:
            return {"status":"failed","errors":["mediacrawler_exit"]}
        return _import(directory, root, task, platform, importer)


PLATFORM_CODES = {"xiaohongshu": "xhs", "douyin": "dy"}


def _headless(task):
    """默认静默运行；任务显式要求看浏览器（排查风控/验证码）时才弹窗。"""
    return "false" if task.get("show_browser") else "true"


def _base_command(task, platform, mode, directory):
    return ["uv", "run", "main.py", "--platform", PLATFORM_CODES[platform],
            "--lt", "qrcode", "--type", mode,
            "--crawler_max_notes_count", str(task["limit"]),
            "--max_concurrency_num", "1", "--get_comment", "false",
            "--get_sub_comment", "false", "--get_media", "true",
            "--save_data_option", "jsonl", "--save_data_path", str(directory),
            "--headless", _headless(task)]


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
        command = _base_command(task, platform, "search", directory) + ["--keywords", keywords,
                                                                      "--start", "1"]
        result = runner(command, cwd=project, env=_env(), timeout=1800, check=False)
        if result.returncode:
            return {"status": "failed", "errors": ["mediacrawler_exit"]}
        return _import(directory, root, task, platform, importer)


def _env():
    env = os.environ.copy()
    env.pop("VIRTUAL_ENV", None)
    return env
