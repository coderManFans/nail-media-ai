"""演示数据卷初始化与本地图片导入（DEPLOY-BR-002）。

原则：
- 只写 `--root` 指定的素材库目录（容器里是独立的 demo 数据卷），不触碰其它素材库；
- 首次启动导入 `demo/seed/images` 样例图片并聚类，写 `demo-seed.json` 报告；
- 导入图片做两类去重：sha256 精确重复、感知哈希相近重复（阈值同采集链路 `similar`）；
- 重复启动幂等：已有报告或已有素材时直接跳过，返回 seeded=False；
- 不访问网络、不触发 AI 推理（打标走既有任务链路，AI 不可用时前端明确标识离线演示）。

用法：
  python -m nail_media.service.demo.seed --root /app/runtime/media-library --seed-dir /app/demo/seed/images
  python -m nail_media.service.demo.seed --root /app/runtime/media-library --import-dir /app/demo/seed/import-sample
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import time
from pathlib import Path

from nail_media.repository import collection_provenance
from nail_media.tool.media.image_processing import inspect_image, similar

REPORT_NAME = "demo-seed.json"
SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
DEMO_RUN_ID = "demo-seed"
DEMO_TASK_ID = "demo-seed"


def ensure_schema(db: sqlite3.Connection) -> None:
    db.execute("CREATE TABLE IF NOT EXISTS crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT NOT NULL, payload TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS crawler_observations (
        platform TEXT NOT NULL, keyword TEXT NOT NULL, observed_sha TEXT NOT NULL,
        match_type TEXT NOT NULL, asset_sha TEXT NOT NULL,
        PRIMARY KEY(platform, keyword, observed_sha))""")
    collection_provenance.ensure(db)


def _candidate_files(src: Path) -> list[Path]:
    return sorted(p for p in src.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES and not p.name.startswith("."))


def import_images(root: Path | str, src_dir: Path | str, *, source: str = "demo") -> dict:
    """把目录里的图片导入素材库；返回新增/重复/近似重复/失败计数。"""
    root = Path(root).resolve()
    src = Path(src_dir)
    if not src.is_dir():
        raise FileNotFoundError(str(src))
    images = root / "images"
    images.mkdir(parents=True, exist_ok=True)
    report = {"source": source, "directory": str(src), "total": 0, "imported": 0,
              "duplicates": 0, "near_duplicates": 0, "failed": 0, "items": []}
    db_path = root / "catalog.sqlite3"
    with sqlite3.connect(db_path) as db:
        ensure_schema(db)
        rows = db.execute("SELECT sha256, phash FROM crawler_assets").fetchall()
        for path in _candidate_files(src):
            report["total"] += 1
            try:
                info = inspect_image(path)
            except Exception as exc:
                report["failed"] += 1
                report["items"].append({"file": path.name, "result": "failed", "error": type(exc).__name__})
                continue
            if any(sha == info["sha256"] for sha, _phash in rows):
                report["duplicates"] += 1
                report["items"].append({"file": path.name, "result": "duplicate", "sha256": info["sha256"]})
                continue
            if any(similar(phash, info["phash"]) for _sha, phash in rows):
                report["near_duplicates"] += 1
                report["items"].append({"file": path.name, "result": "near_duplicate", "sha256": info["sha256"]})
                continue
            target = images / (info["sha256"] + path.suffix.lower())
            shutil.copyfile(path, target)
            payload = {"sha256": info["sha256"], "phash": info["phash"],
                       "width": info["width"], "height": info["height"], "path": str(target)}
            db.execute("INSERT OR IGNORE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                       (info["sha256"], info["phash"], json.dumps(payload, ensure_ascii=False)))
            db.execute("""INSERT OR IGNORE INTO crawler_observations
                (platform, keyword, observed_sha, match_type, asset_sha) VALUES (?,?,?,?,?)""",
                       ("demo", path.stem, info["sha256"], "seed", info["sha256"]))
            collection_provenance.record(
                db,
                {"id": DEMO_TASK_ID, "_run_id": DEMO_RUN_ID, "platform": "demo", "keyword": path.stem},
                observed_sha=info["sha256"], asset_sha=info["sha256"],
                match_type="seed", source_domain="demo")
            db.commit()
            rows.append((info["sha256"], info["phash"]))
            report["imported"] += 1
            report["items"].append({"file": path.name, "result": "imported", "sha256": info["sha256"]})
    return report


def cluster(root: Path | str) -> dict:
    """聚类（打标只跑代表图、检索依赖 image_clusters），复用既有 cluster_pipeline。"""
    from nail_media.service.analysis import cluster_pipeline
    return cluster_pipeline.run(Path(root))


def _asset_count(root: Path) -> int:
    path = Path(root) / "catalog.sqlite3"
    if not path.is_file():
        return 0
    try:
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='crawler_assets'").fetchone():
                return 0
            return db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0]
    except sqlite3.Error:
        return 0


def _write_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def seed_if_needed(root: Path | str, seed_dir: Path | str, *, report_path: Path | str | None = None) -> dict:
    """首次启动初始化演示数据；已有报告或已有素材时跳过（幂等，重启不丢数据）。"""
    root = Path(root).resolve()
    seed_path = Path(seed_dir)
    report_file = Path(report_path) if report_path else root / REPORT_NAME
    if report_file.is_file() or _asset_count(root) > 0:
        return {"seeded": False, "reason": "already_initialized", "root": str(root),
                "assets": _asset_count(root), "report": str(report_file)}
    if not seed_path.is_dir():
        raise FileNotFoundError(str(seed_path))
    root.mkdir(parents=True, exist_ok=True)
    imported = import_images(root, seed_path, source="demo-seed")
    clustered = cluster(root)
    report = {
        "schema": "nail-media-demo-seed-report/1",
        "seeded": True,
        "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "root": str(root),
        "seed_dir": str(seed_path),
        "import": imported,
        "cluster": clustered,
    }
    _write_report(report_file, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="演示数据初始化 / 本地图片导入与去重")
    parser.add_argument("--root", type=Path, default=Path("runtime/media-library"))
    parser.add_argument("--seed-dir", type=Path, help="首次启动时导入的样例图片目录")
    parser.add_argument("--import-dir", type=Path, help="额外导入一个目录（含去重）并追加报告")
    parser.add_argument("--report", type=Path, help="报告路径（默认 <root>/demo-seed.json）")
    parser.add_argument("--no-cluster", action="store_true", help="导入后不重算聚类")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    report_file = (args.report or (root / REPORT_NAME)).resolve()
    if args.seed_dir:
        result = seed_if_needed(root, args.seed_dir, report_path=report_file)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.import_dir:
        imported = import_images(root, args.import_dir, source="import")
        clustered = None if args.no_cluster else cluster(root)
        existing = {}
        if report_file.is_file():
            try:
                existing = json.loads(report_file.read_text(encoding="utf-8"))
            except ValueError:
                existing = {}
        history = list(existing.get("imports") or [])
        history.append({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "import": imported, "cluster": clustered})
        existing.update({"root": str(root), "imports": history})
        _write_report(report_file, existing)
        print(json.dumps({"import": imported, "cluster": clustered}, ensure_ascii=False, indent=2))
        return int(bool(imported["failed"]))
    parser.error("需要 --seed-dir 或 --import-dir")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
