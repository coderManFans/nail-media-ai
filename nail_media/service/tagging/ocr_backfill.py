"""给已有标签的素材补图片文字（不动标签本身）。

打标链路已经会在打标时顺手写 `text`；这个工具只补历史素材：
读取 `image_tags.payload`，缺 `text` 或 `text_source` 的才处理，写入 OCR 结果后原样写回，
其余字段一个都不改。OCR 走本地 Vision 框架，约 0.2 秒/张，可以说几乎免费。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from nail_media.tool.vision import ocr as ocr_tool


def pending(root, model="qwen2.5vl:7b", version="v2"):
    """统计还需要补文字的素材数（没有 text 字段或来源未知）。"""
    path = Path(root) / "catalog.sqlite3"
    with sqlite3.connect(path) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='image_tags'").fetchone():
            return 0
        rows = db.execute("SELECT payload FROM image_tags WHERE model=? AND version=? AND status IN ('success','review')",
                          (model, version)).fetchall()
    missing = 0
    for (raw,) in rows:
        try:
            payload = json.loads(raw)
        except ValueError:
            missing += 1
            continue
        if not payload.get("text_source") or payload.get("text_source") == "unavailable":
            missing += 1
    return missing


def run(root, *, limit=200, model="qwen2.5vl:7b", version="v2",
        recognizer=ocr_tool.recognize) -> dict:
    root = Path(root).resolve()
    path = root / "catalog.sqlite3"
    if not path.is_file():
        raise FileNotFoundError(path)
    report = {"processed": 0, "filled": 0, "empty": 0, "unavailable": 0, "errors": []}
    with sqlite3.connect(path) as db:
        rows = db.execute(
            "SELECT image_sha,payload FROM image_tags WHERE model=? AND version=? "
            "AND status IN ('success','review') ORDER BY updated_at DESC, image_sha LIMIT ?",
            (model, version, limit)).fetchall()
        assets = dict(db.execute("SELECT sha256,payload FROM crawler_assets"))
        for sha, raw in rows:
            try:
                payload = json.loads(raw)
            except ValueError:
                report["errors"].append({"image_sha": sha, "error": "invalid_payload"})
                continue
            if payload.get("text_source") in ocr_tool.AVAILABLE_BACKENDS:
                continue
            report["processed"] += 1
            asset = assets.get(sha)
            if not asset:
                report["errors"].append({"image_sha": sha, "error": "missing_asset"})
                continue
            image = root / "images" / Path(json.loads(asset)["path"]).name
            try:
                outcome = recognizer(image) or {}
            except Exception as exc:
                report["errors"].append({"image_sha": sha, "error": type(exc).__name__})
                continue
            backend = outcome.get("backend") or "unavailable"
            payload["text"] = str(outcome.get("text") or "")[:300]
            payload["text_source"] = backend
            report["unavailable" if backend == "unavailable" else
                   ("filled" if payload["text"] else "empty")] += 1
            db.execute("UPDATE image_tags SET payload=? WHERE image_sha=? AND model=? AND version=?",
                       (json.dumps(payload, ensure_ascii=False), sha, model, version))
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--model", default="qwen2.5vl:7b")
    parser.add_argument("--version", default="v2")
    parser.add_argument("--lock-fd", type=int)
    args = parser.parse_args()
    from nail_media.common.production_lock import production_lock
    with production_lock(args.root, args.lock_fd):
        print(json.dumps(run(args.root, limit=args.limit, model=args.model, version=args.version),
                         ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())