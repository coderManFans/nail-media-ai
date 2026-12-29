"""本地素材彻底删除：仅处理已标记删除的素材，带写保护与显式授权。

云端删除时物理删除 COS 对象，本地先写删除标记；本路由为用户二次确认后的本地
彻底清理入口：删除本地图片文件 + 库中该 sha 的全部关联记录与删除标记，
使缩略图与「已删除」条目一并从素材管理列表消失。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from nail_media.repository.asset_deletion_marks import TABLE as DELETION_MARKS_TABLE
from nail_media.repository.asset_purge import purge_asset_records


class LocalPurgeInput(BaseModel):
    shas: list[str] = Field(default_factory=list, max_length=500)
    confirm_authorized: bool = False


def register(app: FastAPI, ctx) -> None:
    @app.post("/api/assets/purge-local")
    def purge_local(body: LocalPurgeInput, request: Request):
        ctx.check_write(request)
        if not body.confirm_authorized:
            raise HTTPException(403, "真实清理本地素材需显式确认已授权")
        targets = sorted({str(s).lower() for s in body.shas if s})
        if not targets:
            raise HTTPException(400, "未提供要清理的 sha")

        db_path = ctx.root / "catalog.sqlite3"
        if not db_path.is_file():
            raise HTTPException(503, "Catalog not initialized")
        images_dir = (ctx.root / "images").resolve()
        placeholders = ",".join("?" for _ in targets)
        purged: list[str] = []
        cleaned: list[str] = []
        skipped: list[dict] = []
        missing: list[str] = []
        failed: list[dict] = []
        freed_bytes = 0

        with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if DELETION_MARKS_TABLE not in tables:
                return {
                    "purged": 0, "purged_shas": [], "removed_records": 0, "by_table": {},
                    "skipped": [], "missing": targets, "failed": [], "freed_bytes": 0,
                }
            marks = {
                r[0] for r in db.execute(
                    f"SELECT sha256 FROM {DELETION_MARKS_TABLE} WHERE sha256 IN ({placeholders})",
                    targets,
                )
            }
            paths = {}
            if "crawler_assets" in tables:
                paths = {
                    r[0]: r[1] for r in db.execute(
                        f"SELECT sha256,payload FROM crawler_assets WHERE sha256 IN ({placeholders})",
                        targets,
                    )
                }

        for sha in targets:
            if sha not in marks:
                skipped.append({"sha": sha, "reason": "未标记删除，不允许清理"})
                continue
            raw = paths.get(sha)
            name = ""
            if raw:
                try:
                    name = Path(json.loads(raw).get("path", "")).name
                except (ValueError, TypeError, AttributeError):
                    name = ""
            if name:
                target = images_dir / name
                try:
                    resolved = target.resolve()
                    if target.is_symlink() or resolved.parent != images_dir:
                        failed.append({"sha": sha, "error": "非法本地图片路径"})
                        continue
                    if resolved.is_file():
                        size = resolved.stat().st_size
                        resolved.unlink()
                        purged.append(sha)
                        freed_bytes += size
                    else:
                        missing.append(sha)
                except OSError as exc:
                    failed.append({"sha": sha, "error": str(exc)})
                    continue
            else:
                missing.append(sha)
            # 文件已删或本就不存在（历史已清理项）：一并清除数据库记录与删除标记
            cleaned.append(sha)

        removed = purge_asset_records(db_path, cleaned) if cleaned else {"removed_records": 0, "by_table": {}}
        return {
            "purged": len(purged),
            "purged_shas": cleaned,
            "removed_records": removed["removed_records"],
            "by_table": removed["by_table"],
            "skipped": skipped,
            "missing": missing,
            "failed": failed,
            "freed_bytes": freed_bytes,
        }
