"""给历史标签补写 `has_face` 标识（TAG-BR-006 / COS-BR-006）。

只补充 `has_face`/`has_face_source`（以及 has_face=true 时把 recommendation_eligible 置 false），
不改 content_type/颜色/款式/人工标签。检测器不可用时跳过并明确报告，不假装无人脸。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from nail_media.tool.vision import face as face_tool

VERSION = "v2"
MODEL = "qwen2.5vl:7b"


def run(root, *, detector=face_tool.detect, model=MODEL, version=VERSION,
        lock_fd=None) -> dict:
    root = Path(root).resolve()
    db_path = root / "catalog.sqlite3"
    if not db_path.is_file():
        raise FileNotFoundError(db_path)
    report = {"processed": 0, "has_face": 0, "no_face": 0, "skipped": 0,
              "unavailable": 0, "errors": []}
    with sqlite3.connect(db_path) as db:
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "image_tags" not in tables or "crawler_assets" not in tables:
            raise ValueError("catalog 缺少 image_tags 或 crawler_assets")
        asset_paths = {}
        for sha, payload in db.execute("SELECT sha256, payload FROM crawler_assets"):
            try:
                path = Path(json.loads(payload)["path"]).name
            except (ValueError, TypeError, KeyError):
                continue
            asset_paths[sha] = root / "images" / path
        rows = db.execute(
            "SELECT image_sha, payload FROM image_tags "
            "WHERE model=? AND version=? AND status IN ('success','review')",
            (model, version)).fetchall()
        for sha, raw in rows:
            report["processed"] += 1
            try:
                data = json.loads(raw or "{}")
            except (ValueError, TypeError):
                report["errors"].append({"image_sha": sha, "error": "invalid_payload"})
                continue
            image = asset_paths.get(sha)
            if image is None or not image.is_file():
                report["errors"].append({"image_sha": sha, "error": "missing_image"})
                continue
            outcome = detector(image) or {}
            if outcome.get("backend") == face_tool.UNAVAILABLE:
                report["unavailable"] += 1
                report["skipped"] += 1
                continue
            has_face = bool(outcome.get("has_face"))
            data["has_face"] = has_face
            data["has_face_source"] = outcome.get("backend") or "vision"
            if has_face:
                data["recommendation_eligible"] = False
                report["has_face"] += 1
            else:
                report["no_face"] += 1
            with db:
                db.execute(
                    "UPDATE image_tags SET payload=?, updated_at=CURRENT_TIMESTAMP "
                    "WHERE image_sha=? AND model=? AND version=?",
                    (json.dumps(data, ensure_ascii=False), sha, model, version))
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description="为历史标签补写是否有人脸标识")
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
