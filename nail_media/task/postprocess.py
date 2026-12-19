"""Process library backlog after collection, without repeating network collection."""
import time
import json
from nail_media.repository.processing_runs import ProcessingRuns
from nail_media.repository.task_runs import TaskRuns
from nail_media.common.production_lock import production_lock

def stages(root, limit):
    from nail_media.tool.media import video_frames
    from nail_media.service.analysis import cluster_pipeline
    from nail_media.service.tagging import tag_pipeline
    from nail_media.service.search import recommendation
    from nail_media.service.search import visual_search
    return [
        ("frames", lambda: video_frames.process(root, limit=limit)),
        ("cluster", lambda: cluster_pipeline.run(root)),
        ("primary_tags", lambda: tag_pipeline.run(root, limit=limit, representatives_only=True)),
        ("recommendation", lambda: recommendation.run(root)),
        ("index", lambda: visual_search.index(root, visual_search.Encoder(), limit=limit)),
    ]

def run(task, root, *, factory=stages, run_id=None):
    selected = task.get("postprocess", [])
    if not selected:
        return []
    steps = [(name,fn) for name,fn in factory(root,min(20,task["limit"])) if name in selected]
    store = ProcessingRuns(root) if run_id else None
    if store:
        store.create(run_id,task,[name for name,_ in steps])
    return _execute(steps,store,run_id)

def _execute(steps,store,run_id):
    results = []
    previous = {r['stage']:r for r in store.rows(run_id)} if store else {}
    for name, fn in steps:
        if previous.get(name,{}).get('status') == 'success':
            results.append(json.loads(previous[name]['payload']))
            continue
        if store:
            store.begin(run_id,name)
        started = time.monotonic()
        try:
            report = fn()
            failed = isinstance(report, dict) and bool(report.get("errors") or report.get("failed"))
            results.append({"stage": name, "status": "failed" if failed else "success",
                            "seconds": round(time.monotonic()-started, 3)})
        except Exception as exc:
            results.append({"stage": name, "status": "failed", "error": type(exc).__name__,
                            "seconds": round(time.monotonic()-started, 3)})
        if store:
            store.finish(run_id,name,results[-1])
        if results[-1]["status"] == "failed":
            break
    return results


def resume(root, run_id, *, factory=stages, inherited_fd=None):
    with production_lock(root,inherited_fd):
        store = ProcessingRuns(root)
        config = store.config(run_id)
        history=TaskRuns(root)
        original=history.get(run_id)
        if original and original['state'] not in ('failed','blocked','success','empty_or_filtered'):
            raise ValueError('Run cannot resume processing')
        available = dict(factory(root,min(20,config["limit"])))
        steps = [(row["stage"],available[row["stage"]]) for row in store.rows(run_id)]
        results=_execute(steps,store,run_id)
        history.update_processing(run_id,results)
        return results

if __name__ == "__main__":
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("--root",required=True)
    p.add_argument("--resume",required=True)
    p.add_argument("--lock-fd",type=int)
    a=p.parse_args()
    result=resume(a.root,a.resume,inherited_fd=a.lock_fd)
    print(json.dumps(result,ensure_ascii=False),flush=True)
    raise SystemExit(int(any(s["status"]=="failed" for s in result)))
