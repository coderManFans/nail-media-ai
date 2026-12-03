import pytest
from nail_media.postprocess import run,resume
from nail_media.processing_runs import ProcessingRuns
from nail_media.production_lock import production_lock

def test_resume_skips_successful_stages(tmp_path):
    calls=[]
    def factory(root,limit):
        def tag():
            calls.append("tags")
            return {"failed":int(calls.count("tags")==1)}
        return [("frames",lambda:calls.append("frames")),("primary_tags",tag),("index",lambda:calls.append("index"))]
    task={"limit":3,"postprocess":["frames","primary_tags","index"]}
    assert run(task,tmp_path,factory=factory,run_id="a")[-1]["status"]=="failed"
    assert [r["status"] for r in ProcessingRuns(tmp_path).rows("a")]==["success","failed","pending"]
    assert resume(tmp_path,"a",factory=factory)[-1]["status"]=="success"
    assert calls==["frames","tags","tags","index"]
    assert [r["attempts"] for r in ProcessingRuns(tmp_path).rows("a")]==[1,2,1]
    resume(tmp_path,"a",factory=factory)
    assert calls==["frames","tags","tags","index"]

def test_interrupted_stage_retried(tmp_path):
    store=ProcessingRuns(tmp_path)
    store.create("a",{"limit":1},["index"])
    store.begin("a","index")
    assert resume(tmp_path,"a",factory=lambda *_:[("index",lambda:{})])[0]["status"]=="success"
    assert store.rows("a")[0]["attempts"]==2

def test_resume_rejects_busy_root(tmp_path):
    with production_lock(tmp_path):
        with pytest.raises(BlockingIOError):
            resume(tmp_path,"a")

def test_unknown_run(tmp_path):
    with pytest.raises(ValueError):
        resume(tmp_path,"missing")
