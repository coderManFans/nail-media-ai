import pytest
from nail_media.task.postprocess import run,resume
from nail_media.repository.processing_runs import ProcessingRuns
from nail_media.common.production_lock import production_lock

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

def test_resume_updates_original_history(tmp_path):
    from nail_media.repository.task_runs import TaskRuns
    history=TaskRuns(tmp_path)
    key=history.start("a")
    history.attempt(key,1,0,{"status":"success"})
    run({"limit":1,"postprocess":["index"]},tmp_path,run_id=key,factory=lambda *_:[("index",lambda:{"failed":1})])
    history.finish(key,"failed",{"status":"success"})
    resume(tmp_path,key,factory=lambda *_:[("index",lambda:{})])
    result=history.get(key)
    assert result["state"]=="success"
    assert len(result["attempts"])==1
    assert result["payload"]["processing"][0]["status"]=="success"

def test_cancelled_run_cannot_resume(tmp_path):
    from nail_media.repository.task_runs import TaskRuns
    history=TaskRuns(tmp_path)
    key=history.start("a")
    store=ProcessingRuns(tmp_path)
    store.create(key,{"limit":1},["index"])
    history.finish(key,"cancelled")
    with pytest.raises(ValueError):
        resume(tmp_path,key,factory=lambda *_:pytest.fail("must not execute"))

def test_resume_preserves_checkpoint_order_and_limit(tmp_path):
    calls=[]
    limits=[]
    def factory(root,limit):
        limits.append(limit)
        def first():
            calls.append("frames")
            return {"failed":int(calls.count("frames")==1)}
        return [("frames",first),("index",lambda:calls.append("index"))]
    run({"limit":50,"postprocess":["index","frames"]},tmp_path,factory=factory,run_id="order")
    resume(tmp_path,"order",factory=factory)
    assert calls==["frames","frames","index"]
    assert limits==[20,20]
