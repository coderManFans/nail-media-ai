"""补全重跑后漏填的款式依据（TAG-BR-009）。

只处理非人工标签、内容类型 finished 且存在 missing_style_evidence 的 v2 标签，
按 fill_missing_style_evidence 复用描述/视觉依据补全并重算复核状态；人工标签不动。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from nail_media.model.tag_schema import fill_missing_style_evidence

MODEL = "qwen2.5vl:7b"
VERSION = "v2"


def run(root, *, model=MODEL, version=VERSION) -> dict:
    root = Path(root).resolve()
    db_path = root / "catalog.sqlite3"
    if not db_path.is_file():
        raise FileNotFoundError(db_path)
    report = {"scanned": 0, "updated": 0, "unchanged": 0,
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
            "SELECT image_sha, status, payload FROM image_tags "
            "WHERE model=? AND version=?", (model, version)).fetchall()
        for sha, status, raw in rows:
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
            before = (json.dumps(data, ensure_ascii=False, sort_keys=True), status)
            fill_missing_style_evidence(data)
            new_status = "success" if not data.get("need_review") else "review"
            after = (json.dumps(data, ensure_ascii=False, sort_keys=True), new_status)
            if after == before:
                report["unchanged"] += 1
                continue
            with db:
                db.execute(
                    "UPDATE image_tags SET payload=?, status=?, updated_at=CURRENT_TIMESTAMP "
                    "WHERE image_sha=? AND model=? AND version=?",
                    (json.dumps(data, ensure_ascii=False), new_status,
                     sha, model, version))
            report["updated"] += 1
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description="补全重跑后漏填的款式依据")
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
