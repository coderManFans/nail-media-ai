import sqlite3
from PIL import Image
from nail_media.repository.catalog import Catalog
from nail_media.tool.crawler.icrawler_engine import run_icrawler_task

def test_ingestion(tmp_path):
    def crawl(keyword,limit,directory):
        Image.new("RGB",(240,240),"red").save(directory/"a.png")
        Image.new("RGB",(240,240),"red").save(directory/"b.png")
    catalog=Catalog(tmp_path/"catalog.sqlite3")
    task={"id":"baidu-test","keyword":"猫眼美甲","limit":2}
    first=run_icrawler_task(task,catalog,tmp_path,crawl=crawl)
    second=run_icrawler_task(task,catalog,tmp_path,crawl=crawl)
    assert first["status"]=="success"
    assert first["found"]==2
    assert first["downloaded"]==1
    assert first["duplicates"]==1
    assert second["downloaded"]==0
    assert second["inserted"]==0
    with sqlite3.connect(catalog.path) as db:
        assert db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0]==1
        assert db.execute("SELECT COUNT(*) FROM crawler_observations").fetchone()[0]==1
    assert len(list((tmp_path/"images").iterdir()))==1


def test_broken_image_is_reported_as_image_problem_not_configuration(tmp_path):
    """单张图片坏了不能报"配置错误"——要指出是哪张、什么错。"""
    def crawl(keyword, limit, directory):
        Image.new("RGB", (240, 240), "red").save(directory / "good.png")
        (directory / "bad.jpg").write_bytes(b"<html>403 Forbidden</html>")

    catalog = Catalog(tmp_path / "catalog.sqlite3")
    report = run_icrawler_task({"id": "baidu-test", "keyword": "美甲", "limit": 2},
                               catalog, tmp_path, crawl=crawl)
    assert report["status"] == "partial"
    assert report["inserted"] == 1
    assert report["errors"] == [{"failure_code": "image_invalid", "name": "bad.jpg",
                                 "error": "UnidentifiedImageError"}] or \
        report["errors"][0]["failure_code"] == "image_invalid"
    assert report["errors"][0]["name"] == "bad.jpg"
    from nail_media.common.failure_policy import diagnose
    diagnostic = diagnose(report)[0]
    assert diagnostic["code"] == "image_invalid"
    assert "个别图片" in diagnostic["message"] and diagnostic["retryable"] is True
