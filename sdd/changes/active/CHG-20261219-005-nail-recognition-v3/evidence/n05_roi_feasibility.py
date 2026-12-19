"""N05 分辨率可行性统计（只读业务库，不做任何识别）。

回答的问题：现有素材的像素规模是否足以做关键点几何测量（不是"能不能拍到指甲"）。
"""
import json
import sqlite3
from collections import Counter
from pathlib import Path

from nail_media.tool.vision import geometry as geo

DB = Path("runtime/media-library/catalog.sqlite3")


def main():
    db = sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True)
    rows = db.execute("SELECT payload FROM crawler_assets ORDER BY sha256").fetchall()
    total, feasible, reasons, sizes = 0, 0, Counter(), Counter()
    for (payload,) in rows:
        info = json.loads(payload)
        total += 1
        ok, reason = geo.feasibility((info["width"], info["height"]))
        feasible += int(ok)
        reasons[reason] += 1
        sizes["%dx%d" % (info["width"], info["height"])] += 1
    print(json.dumps({"total": total, "feasible": feasible,
                      "feasible_ratio": round(feasible / total, 4),
                      "reasons": dict(reasons),
                      "top_sizes": sizes.most_common(8),
                      "min_side_required": geo.MIN_IMAGE_SIDE}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
