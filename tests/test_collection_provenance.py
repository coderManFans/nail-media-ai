import sqlite3
from nail_media.repository.collection_provenance import record, query
from nail_media.repository.task_runs import TaskRuns

def test_run_snapshot_is_immutable(tmp_path):
    runs=TaskRuns(tmp_path)
    task={"id":"a","keyword":"spring","platform":"baidu","limit":10,"cookie":"secret"}
    run=runs.start("a",task)
    task["keyword"]="winter"
    runs.finish(run,"success")
    assert runs.get(run)["config_snapshot"]["keyword"]=="spring"
    assert "cookie" not in runs.get(run)["config_snapshot"]

def test_duplicate_across_runs_and_filters():
    db=sqlite3.connect(":memory:")
    task={"id":"a","platform":"baidu","keyword":"spring","_run_id":"r1"}
    record(db,task,"sha","sha","original")
    record(db,task,"sha","sha","original")
    record(db,{**task,"_run_id":"r2","keyword":"winter"},"sha","sha","exact")
    assert query(db,task_id="a")["total"]==2
    assert query(db,run_id="r2")["items"][0]["match_type"]=="exact"
    assert query(db,end=0)["total"]==0
    assert query(db,limit=1)["total"]==2


def test_http_metrics_do_not_store_signed_urls():
    import logging
    from nail_media.tool.crawler.icrawler_engine import DownloadMetrics
    metrics=DownloadMetrics()
    for msg in ("image #1 https://example.org/a.jpg","Response status code 403, file https://cdn.example.org/a?signature=secret"):
        metrics.emit(logging.LogRecord("downloader",20,"",0,msg,(),None))
    result=metrics.result()
    assert result["logged_downloads"]==1
    assert result["logged_http_failures"]==1
    assert result["http_failures"]==[{"domain":"cdn.example.org","status_code":403,"count":1}]
    assert "secret" not in str(result)


def test_video_event_and_legacy_schema_upgrade():
    db=sqlite3.connect(":memory:")
    db.execute("CREATE TABLE collection_asset_events(run_id TEXT,task_id TEXT,platform TEXT,keyword TEXT,observed_sha TEXT,asset_sha TEXT,match_type TEXT,collected_at REAL,source_domain TEXT,PRIMARY KEY(run_id,observed_sha))")
    db.execute("INSERT INTO collection_asset_events VALUES ('old','a','baidu','','i','i','original',1,NULL)")
    record(db,{"id":"b","platform":"tiktok","_run_id":"new"},"v","v","exact","www.tiktok.com","video")
    assert query(db,run_id="old")["items"][0]["kind"]=="image"
    assert query(db,run_id="new")["items"][0]["kind"]=="video"
