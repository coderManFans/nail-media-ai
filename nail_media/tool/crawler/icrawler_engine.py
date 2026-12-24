import json
import logging
import re
from urllib.parse import urlsplit
import shutil
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from nail_media.tool.media.image_processing import inspect_image, similar
from nail_media.common.failure_policy import classify
from PIL import Image
from nail_media.repository.collection_provenance import record

EXTENSIONS = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}

def asset_path(images, sha):
    for ext in ('', *EXTENSIONS.values()):
        path = images / (sha + ext)
        if path.is_file():
            return path
    return None

class DownloadMetrics(logging.Handler):
    def __init__(self):
        super().__init__()
        self.success = 0
        self.failures = {}
    def emit(self, record):
        message = record.getMessage()
        if re.match(r"image #\d+\s", message):
            self.success += 1
        match = re.search(r"Response status code (\d+), file (https?://\S+)", message)
        if match:
            domain = urlsplit(match[2]).hostname or "unknown"
            key = (domain, int(match[1]))
            self.failures[key] = self.failures.get(key, 0) + 1
    def result(self):
        return {"logged_downloads":self.success,"logged_http_failures":sum(self.failures.values()),
                "http_failures":[{"domain":d,"status_code":s,"count":n} for (d,s),n in sorted(self.failures.items())],
                "measurement":"icrawler_log_events"}

def crawl_baidu(keyword, limit, directory):
    from icrawler.builtin import BaiduImageCrawler
    from icrawler.downloader import ImageDownloader
    sources = {}
    class TrackingDownloader(ImageDownloader):
        def get_filename(self, task, default_ext):
            filename = super().get_filename(task, default_ext)
            sources[Path(filename).name] = urlsplit(task["file_url"]).hostname
            return filename
    crawler = BaiduImageCrawler(downloader_cls=TrackingDownloader,feeder_threads=1, parser_threads=1,
        downloader_threads=1, storage={"root_dir":str(directory)})
    metrics = DownloadMetrics()
    logger = logging.getLogger("downloader")
    logger.addHandler(metrics)
    try:
        crawler.crawl(keyword=keyword,max_num=limit,min_size=(200,200))
    finally:
        logger.removeHandler(metrics)
    return {**metrics.result(), 'file_sources':sources}

def _image_failure_code(exc):
    """循环里单张图片的异常基本都是"这张图用不了"，不是任务配置错。"""
    if isinstance(exc, (OSError, ValueError, KeyError)):
        return "image_invalid"
    return classify(exc)


def run_icrawler_task(task, catalog, root, crawl=crawl_baidu):
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    images=root/"images"
    images.mkdir(exist_ok=True)
    report={"id":task["id"],"engine":"icrawler","started":datetime.now(timezone.utc).isoformat(),
        "found":0,"inserted":0,"downloaded":0,"duplicates":0,"near_duplicates":0,"errors":[]}
    try:
        limit=int(task["limit"])
        if not 1<=limit<=20:
            raise ValueError("limit must be 1..20")
        with TemporaryDirectory(dir=root) as tmp:
            metrics = crawl(task["keyword"],limit,Path(tmp))
            if isinstance(metrics,dict):
                report["download_metrics"] = {k:v for k,v in metrics.items() if k!="file_sources"}
            with sqlite3.connect(catalog.path) as db:
                db.execute("CREATE TABLE IF NOT EXISTS crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT NOT NULL, payload TEXT NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS crawler_observations (platform TEXT, keyword TEXT, observed_sha TEXT, asset_sha TEXT, match_type TEXT, PRIMARY KEY(platform,keyword,observed_sha))")
                for path in sorted(Path(tmp).iterdir())[:limit]:
                    if not path.is_file(): continue
                    report["found"]+=1
                    try:
                        info=inspect_image(path)
                        sha=info["sha256"]
                        with Image.open(path) as im:
                            ext=EXTENSIONS[im.format]
                        target=images/(sha+ext)
                        rows=db.execute("SELECT sha256,phash FROM crawler_assets").fetchall()
                        exact=next((s for s,p in rows if s==sha and asset_path(images,s) is not None),None)
                        near=next((s for s,p in rows if asset_path(images,s) is not None and similar(p,info["phash"])),None) if not exact else None
                        if exact:
                            asset,match=exact,"exact"
                            report["duplicates"]+=1
                        elif near:
                            asset,match=near,"near"
                            report["near_duplicates"]+=1
                        else:
                            asset,match=sha,"original"
                            shutil.copyfile(path,target)
                            db.execute("INSERT OR REPLACE INTO crawler_assets VALUES (?,?,?)",(sha,info["phash"],json.dumps({**info,"path":str(target)})))
                            report["downloaded"]+=1
                        cur=db.execute("INSERT OR IGNORE INTO crawler_observations VALUES (?,?,?,?,?)",("baidu",task["keyword"],sha,asset,match))
                        record(db,task,sha,asset,match,(metrics or {}).get("file_sources",{}).get(path.name) if isinstance(metrics,dict) else None)
                        report["inserted"]+=cur.rowcount
                    except Exception as exc:
                        # 单张图片失败很常见（403 存成网页、图片被截断）。
                        # 必须记下具体是哪张、什么错，否则界面上只会显示"配置错误"，
                        # 让人误以为任务参数配错了。
                        report["errors"].append({
                            "failure_code": _image_failure_code(exc),
                            "name": path.name,
                            "error": type(exc).__name__})
        report["status"]=("partial" if report["inserted"] or report["duplicates"] or report["near_duplicates"] or report["downloaded"] else "failed") if report["errors"] else ("success" if report["found"] else ("failed" if report.get("download_metrics",{}).get("logged_http_failures") else "empty_or_filtered"))
    except Exception as exc:
        report["status"]="failed"
        report["errors"].append(classify(exc))
    report["finished"]=datetime.now(timezone.utc).isoformat()
    with (root/"history.jsonl").open("a",encoding="utf-8") as out:
        out.write(json.dumps(report,ensure_ascii=False)+"\n")
    return report
