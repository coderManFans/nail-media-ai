import hashlib
import json
import sqlite3
import pytest
from nail_media.service.part_review import run
from test_nail_part_consistency import sample

@pytest.fixture
def library(tmp_path):
    (tmp_path/"images").mkdir()
    data=b"fixture"
    sha=hashlib.sha256(data).hexdigest()
    path=tmp_path/"images"/(sha+".jpg")
    path.write_bytes(data)
    with sqlite3.connect(tmp_path/"catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT,payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?)",(sha,json.dumps({"path":str(path)})))
        db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",(sha,"qwen2.5vl:7b","v2","review",json.dumps(sample(nail_part="foot",description="脚趾展示美甲").result())))
    return tmp_path,path

def valid(path,model):
    return {"nail_part":"hand","evidence":"手指","confidence":0.9}

@pytest.mark.parametrize("mode",["missing","corrupt"])
def test_integrity_failure_skips_model(library,mode):
    root,path=library
    if mode=="missing":
        path.unlink()
    else:
        path.write_bytes(b"corrupt")
    calls=[]
    assert run(root,analyzer=lambda *a:calls.append(a),scope="all")["failed"]==1
    assert calls==[]

def test_explicit_retry_and_resume(library):
    root,path=library
    def fail(*args):
        raise TimeoutError()
    assert run(root,analyzer=fail,scope="all")["failed"]==1
    assert run(root,analyzer=valid,scope="all")["processed"]==0
    assert run(root,analyzer=valid,retry_failed=True,scope="all")["review"]==1
    assert run(root,analyzer=valid,retry_failed=True,scope="all")["processed"]==0

@pytest.mark.parametrize("limit",[0,101])
def test_review_limit(library,limit):
    with pytest.raises(ValueError):
        run(library[0],limit=limit,analyzer=valid)


def test_force_relabel_history(library):
    root,path=library
    assert run(root,analyzer=valid,scope="foot")["review"]==1
    assert run(root,analyzer=valid,scope="foot")["processed"]==0
    assert run(root,analyzer=valid,scope="foot",force=True)["review"]==1
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM nail_part_history").fetchone()[0]==1
        assert json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])["nail_part"]=="foot"

def test_selected_relabel(library):
    root,path=library
    assert run(root,analyzer=valid,scope="selected",image_sha="0"*64)["processed"]==0
    assert run(root,analyzer=valid,scope="selected",image_sha=path.stem)["review"]==1


def test_full_retag_proposal(library):
    root,path=library
    assert run(root,scope="foot",full=True,part_analyzer=valid,analyzer=lambda *a:sample(nail_part="hand",colors=["蓝色"]).model_dump())["review"]==1
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        candidate=json.loads(db.execute("SELECT payload FROM nail_part_candidates").fetchone()[0])
        assert candidate["full_tags"]["colors"]==["蓝色"]
        assert json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])["colors"]==["粉色"]


def test_full_selected_and_batch_consistency(library):
    root,path=library
    def full_tags(*args):
        return sample(nail_part="hand",colors=["蓝色"]).model_dump()
    def candidate():
        with sqlite3.connect(root/"catalog.sqlite3") as db:
            return json.loads(db.execute("SELECT payload FROM nail_part_candidates").fetchone()[0])
    assert run(root,scope="foot",full=True,analyzer=full_tags,part_analyzer=valid)["review"]==1
    batch=candidate()
    assert run(root,scope="selected",image_sha=path.stem,force=True,full=True,analyzer=full_tags,part_analyzer=valid)["review"]==1
    assert candidate()==batch
    assert batch["nail_part"]=="hand"


def test_full_disagreement_requires_manual_review(library):
    root,path=library
    assert run(root,scope="foot",full=True,analyzer=lambda *a:sample(nail_part="hand").model_dump(),part_analyzer=lambda *a:{"nail_part":"foot","evidence":"脚趾","confidence":1.0})["review"]==1
    with sqlite3.connect(root/"catalog.sqlite3") as db:
        candidate=json.loads(db.execute("SELECT payload FROM nail_part_candidates").fetchone()[0])
        assert candidate["nail_part"]=="unknown"
        assert candidate["full_tags"]["nail_part"]=="hand"
