"""Process library backlog after collection, without repeating network collection.

打标阶段刻意"尽量做完"：每次采集后把库里所有还没标签的素材排空（受单次上限保护），
而不是只处理 min(20, 采集数量)。理由：自动化要尽可能一次做完，不能让用户反复点"补打标签"。
"""
import sqlite3
import time
import json
from nail_media.repository.processing_runs import ProcessingRuns
from nail_media.repository.task_runs import TaskRuns
from nail_media.common.production_lock import production_lock

TAG_DRAIN_CAP = 400


def pending_tag_count(root):
    """还有多少张素材没有 v2 标签。

    数全部素材（不只看聚类代表图）：没进聚类的图打标链路会跳过它们，
    但它们在界面上同样是"没标签"，报表必须如实反映。
    """
    path = f"{root}/catalog.sqlite3"
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return 0
    try:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        if "crawler_assets" not in tables:
            return 0
        if "image_tags" not in tables:
            # 还没打过任何标签：全部素材都算待打标
            return int(con.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0])
        rows = con.execute(
            "SELECT COUNT(*) FROM crawler_assets a WHERE NOT EXISTS ("
            "SELECT 1 FROM image_tags t WHERE t.image_sha=a.sha256 "
            "AND t.model='qwen2.5vl:7b' AND t.version='v2')").fetchone()[0]
        return int(rows)
    except sqlite3.Error:
        return 0
    finally:
        con.close()


def drain_limit(root, limit):
    """打标目标数量：至少保留原有行为，并把当前待打标量一起做完（有上限保护）。"""
    return min(TAG_DRAIN_CAP, max(min(20, limit), pending_tag_count(root)))


def stages(root, limit):
    from nail_media.tool.media import video_frames
    from nail_media.service.analysis import cluster_pipeline
    from nail_media.service.tagging import tag_pipeline
    from nail_media.service.search import recommendation
    from nail_media.service.search import visual_search
    return [
        ("frames", lambda: video_frames.process(root, limit=limit)),
        ("cluster", lambda: cluster_pipeline.run(root)),
        ("primary_tags", lambda: tag_pipeline.run(root, limit=drain_limit(root, limit),
                                                  representatives_only=True, retry_failed=True)),
        ("recommendation", lambda: recommendation.run(root)),
        ("index", lambda: visual_search.index(root, visual_search.Encoder(),
                                              limit=drain_limit(root, limit))),
    ]

# 打标只处理聚类代表图，所以聚类是它的前置步骤：勾了打标就必须有聚类
PREREQUISITES = {"primary_tags": "cluster"}


def with_prerequisites(selected):
    """补上被勾选阶段的前置阶段，避免"看着跑了其实一张没打"。"""
    result = list(selected)
    for stage, required in PREREQUISITES.items():
        if stage in result and required not in result:
            result.insert(result.index(stage), required)
    return result


def run(task, root, *, factory=stages, run_id=None):
    selected = with_prerequisites(task.get("postprocess", []))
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
            result = {"stage": name, "status": "failed" if failed else "success",
                      "seconds": round(time.monotonic()-started, 3)}
            if failed:
                # 阶段失败必须留下原因：只记 "failed" 会让"为什么没打上标签"变成无解
                result.update(_failure_detail(report))
            results.append(result)
        except Exception as exc:
            results.append({"stage": name, "status": "failed", "error": type(exc).__name__,
                            "seconds": round(time.monotonic()-started, 3)})
        if store:
            store.finish(run_id,name,results[-1])
        if results[-1]["status"] == "failed":
            break
    return results


def _failure_detail(report):
    """从阶段报告里提炼少量可读信息，避免把整份 report 塞进历史。"""
    if not isinstance(report, dict):
        return {}
    detail = {key: report[key] for key in ("processed", "success", "review", "failed")
              if isinstance(report.get(key), int)}
    errors = report.get("errors") or []
    if errors:
        sample = [item if isinstance(item, str) else
                  {k: item.get(k) for k in ("image_sha", "error", "validation_errors") if item.get(k)}
                  for item in errors[:3]]
        detail["error_samples"] = sample
        detail["error_count"] = len(errors)
    return detail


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
