import sqlite3
from nail_media.collection_provenance import record, query
from nail_media.task_runs import TaskRuns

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
    from nail_media.icrawler_engine import DownloadMetrics
    metrics=DownloadMetrics()
    for msg in ("image #1 https://example.org/a.jpg","Response status code 403, file https://cdn.example.org/a?signature=secret"):
        metrics.emit(logging.LogRecord("downloader",20,"",0,msg,(),None))
    result=metrics.result()
    assert result["logged_downloads"]==1
    assert result["logged_http_failures"]==1
    assert result["http_failures"]==[{"domain":"cdn.example.org","status_code":403,"count":1}]
    assert "secret" not in str(result)
