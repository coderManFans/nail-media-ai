import json
import sqlite3
import pytest
from fastapi.testclient import TestClient
from nail_media.api.application import create_app
from nail_media.repository.collection_provenance import record,query
from nail_media.common.production_lock import production_lock
from test_nail_part_consistency import sample

ORIGIN={"Origin":"http://localhost:5173"}

@pytest.fixture
def workspace(tmp_path,monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES","1")
    raw=json.dumps(sample().result())
    with sqlite3.connect(tmp_path/"catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY,payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT)")
        db.execute("CREATE TABLE nail_part_candidates(image_sha TEXT,source_model TEXT,review_model TEXT,source_payload TEXT,state TEXT,payload TEXT,updated_at TEXT)")
        for sha in ("a","b","legacy"):
            db.execute("INSERT INTO crawler_assets VALUES (?,?)",(sha,'{"width":300,"height":400}'))
        db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",("a","primary","v2","review",raw))
        db.execute("INSERT INTO nail_part_candidates VALUES (?,?,?,?,?,?,?)",("a","primary","backup",raw,"review",json.dumps({"nail_part":"hand","evidence":"手指","confidence":0.9,"original_part":"foot"}),"2026-12-08"))
        record(db,{"id":"task","platform":"baidu","keyword":"spring","_run_id":"r1"},"a","a","original")
        record(db,{"id":"task","platform":"baidu","keyword":"winter","_run_id":"r2"},"a","a","exact")
        record(db,{"id":"other","platform":"douyin","keyword":"spring","_run_id":"r3"},"b","b","original")
        db.execute("UPDATE collection_asset_events SET collected_at=CASE run_id WHEN 'r1' THEN 100 WHEN 'r2' THEN 200 ELSE 300 END")
    return tmp_path,TestClient(create_app(tmp_path))

def confirm(client,headers=ORIGIN):
    return client.post("/api/nail-part-candidates/a/confirm?source_model=primary&review_model=backup",headers=headers)

@pytest.mark.parametrize("params,expected",[
    ({},["b","a","legacy"]),
    ({"platform":"baidu"},["a"]),
    ({"keyword":"spring"},["b","a"]),
    ({"task_id":"task","run_id":"r2","keyword":"winter"},["a"]),
    ({"run_id":"r2","keyword":"spring"},[]),
    ({"start":100,"end":200},["a"]),
    ({"start":200,"end":300},["a"]),
    ({"start":300},["b"]),
    ({"limit":1,"offset":1},["a"]),
])
def test_asset_filter_matrix(workspace,params,expected):
    _,client=workspace
    response=client.get("/api/assets",params=params)
    assert response.status_code==200
    assert [x["image_sha"] for x in response.json()["items"]]==expected

def test_asset_provenance_isolated(workspace):
    _,client=workspace
    result=client.get("/api/assets/a/provenance").json()
    assert result["total"]==2
    assert [x["run_id"] for x in result["items"]]==["r2","r1"]
    assert client.get("/api/assets/legacy/provenance").json()["total"]==0

def test_confirmation_preserves_original_and_rejects_repeat(workspace):
    root,client=workspace
    assert confirm(client).status_code==200
    assert confirm(client).status_code==409
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        assert json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])["nail_part"]=="foot"
        manual=json.loads(db.execute("SELECT payload FROM manual_tags").fetchone()[0])
        assert manual["nail_part"]=="hand"
        assert manual["colors"]==["粉色"]
        assert db.execute("SELECT state FROM nail_part_candidates").fetchone()[0]=="confirmed"

@pytest.mark.parametrize("mode",["manual","stale","unknown","failed"])
def test_confirmation_rejects_unsafe_candidate(workspace,mode):
    root,client=workspace
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        if mode=="manual":
            db.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY,payload TEXT)")
            db.execute("INSERT INTO manual_tags VALUES ('a','{}')")
        elif mode=="stale":
            db.execute("UPDATE image_tags SET payload='{}'")
        elif mode=="unknown":
            db.execute("UPDATE nail_part_candidates SET payload=?",(json.dumps({"nail_part":"unknown","evidence":"不清楚","confidence":0.1}),))
        else:
            db.execute("UPDATE nail_part_candidates SET state='failed'")
    assert confirm(client).status_code==409

def test_confirmation_requires_origin_and_lock(workspace):
    root,client=workspace
    assert confirm(client,{}).status_code==403
    with production_lock(root):
        assert confirm(client).status_code==409

def test_missing_provenance_read_does_not_create_table():
    with sqlite3.connect(":memory:") as db:
        assert query(db)=={"total":0,"items":[]}
        assert not db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()

def test_provenance_rollback():
    with sqlite3.connect(":memory:") as db:
        from nail_media.repository.collection_provenance import ensure
        ensure(db)
        with pytest.raises(RuntimeError):
            with db:
                record(db,{"id":"a","platform":"baidu","_run_id":"r"},"a","a","original")
                raise RuntimeError("rollback")
        assert query(db)["total"]==0


def test_reject_candidate(workspace):
    root,client=workspace
    url="/api/nail-part-candidates/a/reject?source_model=primary&review_model=backup"
    assert client.post(url).status_code==403
    assert client.post(url,headers=ORIGIN).status_code==200
    assert client.post(url,headers=ORIGIN).status_code==409
    assert confirm(client).status_code==409

def test_full_candidate_confirmation(workspace):
    root,client=workspace
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        candidate={"nail_part":"hand","evidence":"手指","confidence":0.9,"original_part":"foot","full_tags":sample(nail_part="hand",colors=["蓝色"]).result()}
        db.execute("UPDATE nail_part_candidates SET payload=?",(json.dumps(candidate),))
    assert confirm(client).status_code==200
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        assert json.loads(db.execute("SELECT payload FROM manual_tags").fetchone()[0])["colors"]==["蓝色"]
        assert json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])["colors"]==["粉色"]

def test_retag_job_contract():
    from nail_media.api.application import JobInput
    from pydantic import ValidationError
    assert JobInput(kind="nail_part_review",scope="selected",image_sha="a"*64,full=True).full
    with pytest.raises(ValidationError):
        JobInput(kind="nail_part_review",image_sha="bad")


def test_confirm_refreshes_recommendations(workspace):
    root,client=workspace
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        db.execute("CREATE TABLE image_recommendations(image_sha TEXT,model TEXT,tag_version TEXT,rule_version TEXT,payload TEXT,PRIMARY KEY(image_sha,model,tag_version,rule_version))")
        db.execute("INSERT INTO image_recommendations VALUES ('a','primary','v2','v1','{}')")
    assert confirm(client).status_code==200
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        rows=db.execute("SELECT model,payload FROM image_recommendations WHERE image_sha='a'").fetchall()
        assert len(rows)==1 and rows[0][0]=="manual"
        from nail_media.service.search.recommendation import recommend
        manual=json.loads(db.execute("SELECT payload FROM manual_tags").fetchone()[0])
        assert json.loads(rows[0][1])==recommend(manual)


def test_manual_part_override(workspace):
    root,client=workspace
    url="/api/nail-part-candidates/a/confirm?source_model=primary&review_model=backup&override_part=hand"
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        candidate={"nail_part":"foot","original_part":"foot","evidence":"手指","confidence":1.0,"full_tags":sample(colors=["蓝色"]).result()}
        db.execute("UPDATE nail_part_candidates SET payload=?",(json.dumps(candidate),))
    assert client.post(url,headers=ORIGIN).status_code==200
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        result=json.loads(db.execute("SELECT payload FROM manual_tags").fetchone()[0])
        assert result["nail_part"]=="hand" and result["colors"]==["粉色"]
        assert db.execute("SELECT chosen_part FROM nail_part_decisions").fetchone()[0]=="hand"
        assert json.loads(db.execute("SELECT payload FROM nail_part_candidates").fetchone()[0])["nail_part"]=="foot"
