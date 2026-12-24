import json
import sqlite3
import pytest
from PIL import Image
from nail_media.repository.catalog import Catalog
from nail_media.tool.crawler.icrawler_engine import run_icrawler_task
from nail_media.repository.collection_provenance import query
from test_v031_acceptance import workspace, confirm

def task(run="r1"):
    return {"id":"baidu","platform":"baidu","keyword":"spring","limit":3,"_run_id":run}

@pytest.mark.parametrize("mode,expected",[("mixed","partial"),("invalid","failed"),("empty","empty_or_filtered"),("http","failed"),("exception","failed")])
def test_baidu_failure_matrix(tmp_path,mode,expected):
    catalog=Catalog(tmp_path/"catalog.sqlite3")
    def crawl(keyword,limit,directory):
        if mode=="exception":
            raise TimeoutError("network")
        if mode in ("mixed","invalid"):
            (directory/"bad.jpg").write_bytes(b"<html>error</html>")
        if mode=="mixed":
            Image.new("RGB",(300,300),"red").save(directory/"good.png")
        return {"logged_http_failures":int(mode=="http"),"file_sources":{"good.png":"example.org"}}
    report=run_icrawler_task(task(),catalog,tmp_path,crawl)
    assert report["status"]==expected
    if mode=="mixed":
        assert report["downloaded"]==1
        with sqlite3.connect(catalog.path) as db:
            assert query(db)["items"][0]["source_domain"]=="example.org"

def test_baidu_duplicate_provenance(tmp_path):
    catalog=Catalog(tmp_path/"catalog.sqlite3")
    def crawl(keyword,limit,directory):
        Image.new("RGB",(300,300),"red").save(directory/"good.png")
        return {"file_sources":{"good.png":"example.org"}}
    assert run_icrawler_task(task(),catalog,tmp_path,crawl)["downloaded"]==1
    assert run_icrawler_task(task("r2"),catalog,tmp_path,crawl)["duplicates"]==1
    with sqlite3.connect(catalog.path) as db:
        assert query(db)["total"]==2
        assert query(db,run_id="r2")["items"][0]["match_type"]=="exact"

@pytest.mark.parametrize("params",[{"limit":0},{"limit":101},{"offset":-1},{"start":200,"end":100},{"start":100,"end":100},{"start":"nan"},{"end":"inf"}])
def test_invalid_asset_parameters(workspace,params):
    _,client=workspace
    assert client.get("/api/assets",params=params).status_code==422

def test_manual_status_filter(workspace):
    _,client=workspace
    assert confirm(client).status_code==200
    result=client.get("/api/assets",params={"state":"manual"}).json()
    assert [x["image_sha"] for x in result["items"]]==["a"]
    assert "a" not in [x["image_sha"] for x in client.get("/api/assets",params={"state":"pending"}).json()["items"]]
