"""N01 评测集导出工具（只读业务库，不写业务表，不覆盖任何历史标签）。

产出三个文件：
- `dataset.jsonl`：待人工标注的样本，标签字段一律为 null，且不含 AI 结果（标注者盲标）；
- `predictions.jsonl`：现行 V2 的预测，仅供评测计算，不得作为真值；
- `stats.json`：样本量、分组、split、类别分布与偏差提示。

分组与切分：按感知哈希的近重复组分桶，整组进入 dev 或 locked，避免同源图片跨集泄漏。
"""
import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path

from nail_media.tool.vision.perceptual import DEFAULT_THRESHOLD, group_near_duplicates, hash_images

SHAPES = ("短圆甲", "圆甲", "杏仁甲", "方甲", "方圆甲", "尖甲", "棺材甲", "未知")
LENGTHS = ("短甲", "中长甲", "长甲", "未知")


def _image_path(root, payload):
    return root / "images" / Path(json.loads(payload)["path"]).name


def collect(root):
    """读取素材、现行 V2 标签与人工标签（只读）。"""
    root = Path(root).resolve()
    db_path = root / "catalog.sqlite3"
    if not db_path.is_file():
        raise FileNotFoundError(db_path)
    with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assets = db.execute("SELECT sha256,payload FROM crawler_assets ORDER BY sha256").fetchall()
        predictions = {}
        if "image_tags" in tables:
            for sha, payload in db.execute("SELECT image_sha,payload FROM image_tags WHERE version='v2'"):
                predictions[sha] = json.loads(payload)
        manual = set()
        if "manual_tags" in tables:
            manual = {r[0] for r in db.execute("SELECT image_sha FROM manual_tags")}
        clusters = {}
        if {"image_clusters", "image_cluster_members"} <= tables:
            for sha, cluster in db.execute(
                    "SELECT m.image_sha,m.cluster_id FROM image_cluster_members m"):
                clusters[sha] = cluster
        members = Counter(clusters.values())
    rows = []
    for sha, payload in assets:
        path = _image_path(root, payload)
        rows.append({"image_sha": sha, "path": path, "cluster_id": clusters.get(sha),
                     "cluster_size": members.get(clusters.get(sha), 1),
                     "prediction": predictions.get(sha), "has_manual_tag": sha in manual})
    return root, rows


def build_groups(rows, *, threshold=DEFAULT_THRESHOLD):
    hashes = hash_images(rows["root"], {r["image_sha"]: Path("images") / r["path"].name for r in rows["rows"]})
    groups = group_near_duplicates(hashes, threshold=threshold)
    return {tuple(group) for group in groups}


def split_groups(groups, *, dev_ratio=0.7, salt="nail-v3"):
    """按组切分，组顺序由 salt+组内首元素决定，保证可复现。"""
    if not 0 < dev_ratio < 1:
        raise ValueError("Invalid dev ratio")
    ordered = sorted(groups, key=lambda group: hashlib.sha256((salt + group[0]).encode()).hexdigest())
    dev_count = max(1, round(len(ordered) * dev_ratio)) if len(ordered) > 1 else len(ordered)
    assignment = {}
    for index, group in enumerate(ordered):
        split = "dev" if index < dev_count else "locked"
        for sha in group:
            assignment[sha] = split
    return assignment


def export(root, out_dir, *, dev_ratio=0.7, threshold=DEFAULT_THRESHOLD, salt="nail-v3", annotator=""):
    root, rows = collect(root)
    group_hashes = hash_images(root, {r["image_sha"]: Path("images") / r["path"].name for r in rows})
    groups = group_near_duplicates(group_hashes, threshold=threshold)
    assignment = split_groups({tuple(g) for g in groups}, dev_ratio=dev_ratio, salt=salt)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    dataset, predictions = [], []
    per_group = {}
    for row in rows:
        sha = row["image_sha"]
        group_key = next((g[0] for g in groups if sha in g), sha)
        per_group.setdefault(group_key, []).append(sha)
        dataset.append({"image_sha": sha, "group_id": group_key, "split": assignment[sha],
                        "shape": None, "length": None,
                        "shape_confirmed": False, "length_confirmed": False,
                        "annotator": annotator, "notes": ""})
        prediction = row["prediction"] or {}
        predictions.append({"image_sha": sha, "split": assignment[sha],
                            "v2_content_type": prediction.get("content_type"),
                            "v2_shape": prediction.get("nail_shape"),
                            "v2_length": prediction.get("nail_length"),
                            "v2_status": prediction.get("need_review"),
                            "v2_shape_evidence": prediction.get("visual_evidence", "")[:200],
                            "has_manual_tag": row["has_manual_tag"]})
    (out / "dataset.jsonl").write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in dataset), encoding="utf-8")
    (out / "predictions.jsonl").write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in predictions), encoding="utf-8")

    sizes = Counter(len(v) for v in per_group.values())
    stats = {
        "images": len(rows),
        "groups": len(per_group),
        "group_size_histogram": {str(k): v for k, v in sorted(sizes.items())},
        "split_images": dict(Counter(assignment.values())),
        "split_groups": dict(Counter("dev" if assignment[v[0]] == "dev" else "locked" for v in per_group.values())),
        "dhash_threshold": threshold,
        "dev_ratio": dev_ratio,
        "manual_tags": sum(1 for r in rows if r["has_manual_tag"]),
        "v2_covered": sum(1 for r in rows if r["prediction"]),
        "v2_shape": dict(Counter((r["prediction"] or {}).get("nail_shape") for r in rows)),
        "v2_length": dict(Counter((r["prediction"] or {}).get("nail_length") for r in rows)),
        "v2_content_type": dict(Counter((r["prediction"] or {}).get("content_type") for r in rows)),
        "labels_filled": 0,
        "note": "dataset.jsonl 标签为空，必须人工盲标；predictions.jsonl 不是真值。",
    }
    (out / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return stats