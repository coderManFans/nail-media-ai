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
    env = os.environ.copy()
    env.pop("VIRTUAL_ENV",None)
    root = Path(root).resolve()
    root.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix="mc-",dir=root) as directory:
        command = ["uv","run","main.py","--platform",
                   {"xiaohongshu":"xhs","douyin":"dy"}[platform],
                   "--lt","qrcode","--type","detail","--specified_id",",".join(ids),
                   "--crawler_max_notes_count",str(task["limit"]),
                   "--max_concurrency_num","1","--get_comment","false",
                   "--get_sub_comment","false","--get_media","true",
                   "--save_data_option","jsonl","--save_data_path",directory,
                   "--headless","false"]
        result = runner(command,cwd=project,env=env,timeout=900,check=False)
        if result.returncode:
            return {"status":"failed","errors":["mediacrawler_exit"]}
        report = importer(directory,root,task["limit"],platform,**({"task":task} if task.get("_run_id") else {}))
        return {**report,"status":"partial" if report["errors"] else
                ("success" if report["posts"] else "empty_or_filtered")}
