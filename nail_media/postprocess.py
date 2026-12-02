"""Process library backlog after collection, without repeating network collection."""
import time

def stages(root, limit):
    from . import video_frames, cluster_pipeline, tag_pipeline, recommendation, visual_search
    return [
        ("frames", lambda: video_frames.process(root, limit=limit)),
        ("cluster", lambda: cluster_pipeline.run(root)),
        ("primary_tags", lambda: tag_pipeline.run(root, limit=limit, representatives_only=True)),
        ("recommendation", lambda: recommendation.run(root)),
        ("index", lambda: visual_search.index(root, visual_search.Encoder(), limit=limit)),
    ]

def run(task, root, *, factory=stages):
    selected = task.get("postprocess", [])
    if not selected:
        return []
    results = []
    for name, fn in factory(root, min(20, task["limit"])):
        if name not in selected:
            continue
        started = time.monotonic()
        try:
            report = fn()
            failed = isinstance(report, dict) and bool(report.get("errors") or report.get("failed"))
            results.append({"stage": name, "status": "failed" if failed else "success",
                            "seconds": round(time.monotonic()-started, 3)})
        except Exception as exc:
            results.append({"stage": name, "status": "failed", "error": type(exc).__name__,
                            "seconds": round(time.monotonic()-started, 3)})
        if results[-1]["status"] == "failed":
            break
    return results
