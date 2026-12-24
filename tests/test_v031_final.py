import json
import sqlite3
import time
import sys
import subprocess
from PIL import Image
from nail_media.repository.catalog import Catalog
from nail_media.tool.crawler.icrawler_engine import run_icrawler_task,crawl_baidu
from nail_media.repository.collection_provenance import query
from nail_media.task.local_jobs import Jobs

def test_near_duplicate_source(tmp_path):
    catalog=Catalog(tmp_path/"catalog.sqlite3")
    task={"id":"a","platform":"baidu","keyword":"spring","limit":1,"_run_id":"r1"}
    def crawl(keyword,limit,directory):
        Image.new("RGB",(300,300),"red").save(directory/"a.png")
        return {"file_sources":{"a.png":"one.example"}}
    def near(keyword,limit,directory):
        Image.new("RGB",(300,300),"blue").save(directory/"b.png")
        return {"file_sources":{"b.png":"two.example"}}
    assert run_icrawler_task(task,catalog,tmp_path,crawl)["downloaded"]==1
    assert run_icrawler_task(dict(task,_run_id="r2"),catalog,tmp_path,near)["near_duplicates"]==1
    with sqlite3.connect(catalog.path) as db:
        first=query(db,run_id="r1")["items"][0]
        second=query(db,run_id="r2")["items"][0]
        assert first["asset_sha"]==second["asset_sha"]
        assert second["source_domain"]=="two.example"
        assert second["match_type"]=="near"

def test_installed_icrawler_contract(tmp_path,monkeypatch):
    import pytest
    pytest.importorskip("icrawler")
    from icrawler.builtin import BaiduImageCrawler
    from icrawler.downloader import ImageDownloader
    import inspect
    assert "task" in inspect.signature(ImageDownloader.get_filename).parameters
    def offline(self,**kwargs):
        assert kwargs["max_num"]==1
        assert isinstance(self.downloader,ImageDownloader)
    monkeypatch.setattr(BaiduImageCrawler,"crawl",offline)
    assert crawl_baidu("spring",1,tmp_path)["logged_http_failures"]==0

def test_specialized_job_cancel_releases_lock(tmp_path,monkeypatch):
    import nail_media.task.local_jobs as module
    from nail_media.common.production_lock import production_lock
    real=subprocess.Popen
    def spawn(args,**kwargs):
        assert "nail_media.service.part_review" in args
        assert "--lock-fd" in args
        return real([sys.executable,"-c","import time;time.sleep(60)"],**kwargs)
    monkeypatch.setattr(module.subprocess,"Popen",spawn)
    jobs=Jobs(tmp_path)
    try:
        assert jobs.start("nail_part_review",1)["state"]=="running"
        jobs.cancel()
        jobs.process.wait(timeout=5)
        assert jobs.status()["state"]=="cancelled"
        with production_lock(tmp_path):
            pass
    finally:
        if jobs.process and jobs.process.poll() is None:
            jobs.process.kill()
            jobs.process.wait()
