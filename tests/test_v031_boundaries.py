import logging
import sqlite3
import pytest
from pydantic import ValidationError
from nail_media.service.part_review import PartResult
from nail_media.repository.collection_provenance import query
from nail_media.tool.crawler.icrawler_engine import DownloadMetrics
from nail_media.common.production_lock import production_lock

@pytest.mark.parametrize("part",["hand","foot","both","unknown"])
def test_valid_part_enum(part):
    assert PartResult.model_validate({"nail_part":part,"evidence":"视觉依据","confidence":0.5}).nail_part==part

@pytest.mark.parametrize("changes",[
    {"nail_part":"invalid"},{"confidence":-0.01},{"confidence":1.01},
    {"confidence":"0.9"},{"evidence":""},{"evidence":"x"*301},
    {"unexpected":True},{"confidence":float("nan")},
])
def test_invalid_model_output(changes):
    with pytest.raises(ValidationError):
        PartResult.model_validate({"nail_part":"hand","evidence":"手指","confidence":0.9}|changes)

@pytest.mark.parametrize("confidence",[0.0,1.0])
def test_confidence_boundaries(confidence):
    assert PartResult(nail_part="hand",evidence="手指",confidence=confidence).confidence==confidence

def test_download_metrics_group_failures():
    metrics=DownloadMetrics()
    for status,host in [(403,"a.example"),(403,"a.example"),(429,"a.example"),(503,"b.example")]:
        metrics.emit(logging.LogRecord("downloader",20,"",0,f"Response status code {status}, file https://{host}/x?token=secret",(),None))
    metrics.emit(logging.LogRecord("downloader",20,"",0,"unrelated message",(),None))
    result=metrics.result()
    assert result["logged_http_failures"]==4
    assert result["logged_downloads"]==0
    assert result["http_failures"]==[{"domain":"a.example","status_code":403,"count":2},{"domain":"a.example","status_code":429,"count":1},{"domain":"b.example","status_code":503,"count":1}]
    assert "secret" not in str(result)

def test_legacy_provenance_read_without_migration():
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE collection_asset_events(run_id TEXT,task_id TEXT,platform TEXT,keyword TEXT,observed_sha TEXT,asset_sha TEXT,match_type TEXT,collected_at REAL,source_domain TEXT)")
        db.execute("INSERT INTO collection_asset_events VALUES ('r','t','baidu','','a','a','original',1,NULL)")
        assert query(db)["items"][0]["kind"]=="image"
        assert "kind" not in {r[1] for r in db.execute("PRAGMA table_info(collection_asset_events)")}

def test_lock_released_after_exception(tmp_path):
    with pytest.raises(RuntimeError):
        with production_lock(tmp_path):
            raise RuntimeError("failure")
    with production_lock(tmp_path):
        with pytest.raises(BlockingIOError):
            with production_lock(tmp_path):
                pass

def test_inherited_lock_rejects_wrong_root(tmp_path):
    a=tmp_path/"a"
    b=tmp_path/"b"
    a.mkdir()
    with (a/"production.lock").open("a") as fd:
        with pytest.raises(ValueError):
            with production_lock(b,fd.fileno()):
                pass
