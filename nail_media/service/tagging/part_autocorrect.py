"""低风险部位自动回写：仅在高置信、证据自洽、无人工标签时纠正原始标签。

设计原则
- 只在候选与原始标签不一致、且候选部位能被原始描述/视觉依据支持时才写回；
- 有 `manual_tags` 的素材永不覆盖；
- 每次写回记录 `nail_part_source` / `nail_part_original` 与历史表，可回溯。
"""
import argparse
import json
import sqlite3
from pathlib import Path

from nail_media.common.production_lock import production_lock
from nail_media.model.tag_schema import TagsV2, resolve_part

DEFAULT_MIN_CONFIDENCE = 0.8
APPLICABLE_PARTS = ("hand", "foot", "both")


def apply(root, *, min_confidence=DEFAULT_MIN_CONFIDENCE, limit=100):
    if not 0 <= min_confidence <= 1:
        raise ValueError("Invalid confidence threshold")
    if not 1 <= limit <= 1000:
        raise ValueError("Invalid limit")
    root = Path(root).resolve()
    report = {"processed": 0, "applied": 0, "skipped_low_confidence": 0,
              "skipped_manual": 0, "skipped_contradicted": 0,
              "skipped_same": 0, "skipped_not_applicable": 0,
              "skipped_invalid": 0, "errors": []}
    with production_lock(root):
        with sqlite3.connect(root / "catalog.sqlite3") as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"image_tags", "nail_part_candidates"} <= tables:
                return report
            has_manual = "manual_tags" in tables
            has_history = "nail_part_history" in tables
            rows = db.execute(
                """SELECT c.image_sha,c.source_model,c.review_model,c.source_payload,c.payload,t.payload
                   FROM nail_part_candidates c
                   JOIN image_tags t ON t.image_sha=c.image_sha AND t.model=c.source_model AND t.version='v2'
                   WHERE c.state='review'
                   ORDER BY c.updated_at, c.image_sha LIMIT ?""", (limit,)).fetchall()
            for sha, model, review_model, source_payload, candidate_raw, tag_raw in rows:
                report["processed"] += 1
                try:
                    candidate = json.loads(candidate_raw)
                    tagged = json.loads(tag_raw)
                except ValueError:
                    report["skipped_invalid"] += 1
                    continue
                part = candidate.get("nail_part")
                confidence = candidate.get("confidence")
                if part not in APPLICABLE_PARTS:
                    report["skipped_not_applicable"] += 1
                    continue
                if tagged.get("nail_part") == part:
                    report["skipped_same"] += 1
                    continue
                if not isinstance(confidence, (int, float)) or confidence < min_confidence:
                    report["skipped_low_confidence"] += 1
                    continue
                if has_manual and db.execute("SELECT 1 FROM manual_tags WHERE image_sha=?", (sha,)).fetchone():
                    report["skipped_manual"] += 1
                    continue
                evidence = str(tagged.get("description", "")) + " " + str(tagged.get("visual_evidence", ""))
                resolved, corrected = resolve_part(part, evidence)
                if corrected or resolved != part:
                    report["skipped_contradicted"] += 1
                    continue
                merged = {k: v for k, v in tagged.items() if k in TagsV2.model_fields}
                merged["nail_part"] = part
                try:
                    updated = TagsV2.model_validate(merged).result()
                except Exception as exc:  # 保留原标签，不因单条失败中断整批
                    report["errors"].append({"image_sha": sha, "error": type(exc).__name__})
                    continue
                updated["nail_part_original"] = tagged.get("nail_part")
                updated["nail_part_source"] = "part_review_autocorrect"
                with db:
                    if has_history:
                        db.execute("""INSERT INTO nail_part_history(image_sha,source_model,review_model,source_payload,state,payload)
                                      VALUES (?,?,?,?,?,?)""",
                                   (sha, model, review_model, json.dumps(tagged, ensure_ascii=False),
                                    "autocorrected", json.dumps(updated, ensure_ascii=False)))
                    db.execute("""UPDATE image_tags SET payload=?, updated_at=CURRENT_TIMESTAMP
                                  WHERE image_sha=? AND model=? AND version='v2'""",
                               (json.dumps(updated, ensure_ascii=False), sha, model))
                report["applied"] += 1
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("runtime/media-library"))
    parser.add_argument("--min-confidence", type=float, default=DEFAULT_MIN_CONFIDENCE)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    report = apply(args.root, min_confidence=args.min_confidence, limit=args.limit)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())