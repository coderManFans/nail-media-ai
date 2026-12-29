"""自动纠正历史标签中可由证据确定的内容类型（TAG-BR-007）。

处理非人工且 content_type=finished 的 AI 标签（status=review/failed/success）；
当描述/视觉依据/图片文字命中明确制作过程线索时，按既有纠偏规则改为 process，
保留原值、来源与图片文字等只读字段，人工标签绝不改动。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from nail_media.model.tag_schema import apply_content_correction, strong_process_cues

VERSION = "v2"
MODEL = "qwen2.5vl:7b"


def run(root, *, model=MODEL, version=VERSION) -> dict:
    root = Path(root).resolve()
    db_path = root / "catalog.sqlite3"
    if not db_path.is_file():
        raise FileNotFoundError(db_path)
    report = {"scanned": 0, "corrected": 0, "unchanged": 0,
              "skipped_manual": 0, "errors": []}
    with sqlite3.connect(db_path) as db:
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "image_tags" not in tables:
            raise ValueError("catalog 缺少 image_tags")
        manual_shas = set()
        if "manual_tags" in tables:
            manual_shas = {r[0] for r in db.execute("SELECT image_sha FROM manual_tags")}
        rows = db.execute(
            "SELECT image_sha, payload FROM image_tags "
            "WHERE model=? AND version=? AND status IN ('review','failed','success')",
            (model, version)).fetchall()
        for sha, raw in rows:
            report["scanned"] += 1
            if sha in manual_shas:
                report["skipped_manual"] += 1
                continue
            try:
                data = json.loads(raw or "{}")
            except (ValueError, TypeError):
                report["errors"].append({"image_sha": sha, "error": "invalid_payload"})
                continue
            if not isinstance(data, dict) or data.get("content_type") != "finished":
                report["unchanged"] += 1
                continue
            evidence = " ".join(str(data.get(key) or "") for key in
                                ("description", "visual_evidence", "inference_evidence", "text"))
            if not strong_process_cues(evidence):
                report["unchanged"] += 1
                continue
            apply_content_correction(
                data, force=True, source="auto_content_type")
            with db:
                db.execute(
                    "UPDATE image_tags SET payload=?, updated_at=CURRENT_TIMESTAMP "
                    "WHERE image_sha=? AND model=? AND version=?",
                    (json.dumps(data, ensure_ascii=False), sha, model, version))
            report["corrected"] += 1
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description="自动纠正复核队列中可确定的错误内容类型")
    p.add_argument("--root", type=Path, default=Path("runtime/media-library"))
    p.add_argument("--model", default=MODEL)
    p.add_argument("--version", default=VERSION)
    args = p.parse_args(argv)
    from nail_media.common.production_lock import production_lock
    with production_lock(args.root):
        report = run(args.root, model=args.model, version=args.version)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
