import json
import sqlite3
import hashlib
from nail_media.nail_part_review import run
from test_nail_part_consistency import sample

def test_targeted_review_preserves_original_and_manual(tmp_path):
    images=tmp_path/"images"
    images.mkdir()
    raw=json.dumps(sample().result())
    with sqlite3.connect(tmp_path/"catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT,payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT)")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT,payload TEXT)")
        for i in range(2):
            data=str(i).encode()
            sha=hashlib.sha256(data).hexdigest()
            path=images/(sha+".jpg")
            path.write_bytes(data)
            db.execute("INSERT INTO crawler_assets VALUES (?,?)",(sha,json.dumps({"path":str(path)})))
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",(sha,"qwen2.5vl:7b","v2","success",raw))
            if i==1:
                db.execute("INSERT INTO manual_tags VALUES (?,?)",(sha,"{}"))
    calls=[]
    def analyzer(path,model):
        calls.append(path)
        return {"nail_part":"hand","evidence":"可见手指","confidence":0.9}
    result=run(tmp_path,analyzer=analyzer)
    assert result["review"]==1 and result["protected"]==1
    assert run(tmp_path,analyzer=analyzer)["processed"]==0
    assert len(calls)==1
    with sqlite3.connect(tmp_path/"catalog.sqlite3") as db:
        assert all(r[0]==raw for r in db.execute("SELECT payload FROM image_tags"))
        assert db.execute("SELECT payload FROM manual_tags").fetchone()[0]=="{}"
        assert json.loads(db.execute("SELECT payload FROM nail_part_candidates").fetchone()[0])["nail_part"]=="hand"
