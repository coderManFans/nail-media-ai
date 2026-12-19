"""量化关键点检测在真实素材上的可用率（只读，不改库）。"""
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from nail_media.tool.vision import keypoints

ROOT = Path("runtime/media-library")
limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0

db = sqlite3.connect(f"file:{ROOT/'catalog.sqlite3'}?mode=ro", uri=True)
rows = db.execute("SELECT sha256,payload FROM crawler_assets ORDER BY sha256").fetchall()
if limit:
    rows = rows[:limit]

reasons, ratios, lengths = Counter(), [], Counter()
for sha, payload in rows:
    path = ROOT / "images" / Path(json.loads(payload)["path"]).name
    points, reason = keypoints.detect(path)
    if points is None:
        reasons[f"no_keypoints:{reason}"] += 1
        continue
    measurement = keypoints.measure(points, orientation_ambiguous=(reason == keypoints.ORIENTATION_AMBIGUOUS))
    if measurement["ratio"] is None:
        reasons[f"unmeasured:{measurement['status']}"] += 1
        continue
    reasons["measured"] += 1
    ratios.append(measurement["ratio"])
    lengths[measurement["length"]] += 1

total = len(rows)
print(json.dumps({
    "images": total,
    "outcomes": dict(reasons.most_common()),
    "measured_rate": round(reasons.get("measured", 0) / total, 4) if total else 0,
    "ratio_min_max": [round(min(ratios), 4), round(max(ratios), 4)] if ratios else None,
    "length_distribution": dict(lengths),
}, ensure_ascii=False, indent=2))
