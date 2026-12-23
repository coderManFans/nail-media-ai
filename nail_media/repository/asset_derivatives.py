"""派生成品（asset_derivative）仓储：版本分配、审核状态机、按原图分页查询。

不变量：
- 每个原图的 `version` 在 `BEGIN IMMEDIATE` 内分配（UNIQUE(source_sha, version)）；
- 所有成品初始 `PENDING`，只有人工 `APPROVED` 才能发布；`REJECTED` 必须带原因；
- 处于发布流程（PREPARED/UPLOADED/PUBLISHED）的成品不可改审核状态（409）；
- `local_path` 只接受 root 内相对路径。
"""
from __future__ import annotations

import uuid

from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    canonical_json,
    clamp_page,
    connect,
    page_result,
    require_relative_path,
    require_sha,
    utc_now,
    write_tx,
)

REVIEW_STATES = ("PENDING", "APPROVED", "REJECTED")
LOCKING_PUBLICATION_STATES = ("PREPARED", "UPLOADED", "PUBLISHED")


def _decode(row) -> dict:
    import json

    data = dict(row)
    data["quality_report"] = json.loads(data["quality_report"] or "{}")
    return data


class AssetDerivatives:
    def __init__(self, path):
        self.path = path

    def create(self, source_sha: str, *, parent_id: str | None, run_id: str, output_sha: str,
               derivative_type: str, local_path: str, width: int, height: int, file_size: int,
               quality_report: dict | None = None) -> dict:
        require_sha(source_sha, "source_sha")
        require_sha(output_sha, "output_sha")
        require_relative_path(local_path, "local_path")
        if derivative_type not in ("edited", "upscaled", "cropped", "preview"):
            raise EditingInvalid("未知派生类型")
        if width <= 0 or height <= 0 or file_size <= 0:
            raise EditingInvalid("尺寸与文件大小必须为正")
        report = quality_report or {}
        derivative_id = uuid.uuid4().hex
        stamp = utc_now()
        with connect(self.path) as db:
            with write_tx(db):
                if db.execute("SELECT 1 FROM editing_run WHERE id=?", (run_id,)).fetchone() is None:
                    raise EditingNotFound("运行不存在")
                if db.execute("SELECT 1 FROM crawler_assets WHERE sha256=?", (source_sha,)).fetchone() is None:
                    raise EditingInvalid("原图不存在于 crawler_assets")
                if parent_id is not None:
                    parent = db.execute(
                        "SELECT source_sha FROM asset_derivative WHERE id=?", (parent_id,)).fetchone()
                    if parent is None:
                        raise EditingNotFound("父版本不存在")
                    if parent["source_sha"] != source_sha:
                        raise EditingInvalid("parent_id 必须属于同一原图")
                version = db.execute(
                    "SELECT COALESCE(MAX(version), 0) + 1 FROM asset_derivative WHERE source_sha=?",
                    (source_sha,)).fetchone()[0]
                db.execute(
                    """INSERT INTO asset_derivative
                       (id, source_sha, parent_id, run_id, output_sha, version, derivative_type,
                        local_path, width, height, file_size, quality_report, review_status, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'PENDING',?)""",
                    (derivative_id, source_sha, parent_id, run_id, output_sha, version,
                     derivative_type, local_path, width, height, file_size,
                     canonical_json(report), stamp))
                row = db.execute("SELECT * FROM asset_derivative WHERE id=?", (derivative_id,)).fetchone()
                return _decode(row)

    def get(self, derivative_id: str) -> dict:
        with connect(self.path, readonly=True) as db:
            row = db.execute("SELECT * FROM asset_derivative WHERE id=?", (derivative_id,)).fetchone()
        if row is None:
            raise EditingNotFound("成品不存在")
        return _decode(row)

    def list_by_source(self, source_sha: str, *, limit: int = 20, offset: int = 0) -> dict:
        require_sha(source_sha, "source_sha")
        limit, offset = clamp_page(limit, offset)
        with connect(self.path, readonly=True) as db:
            total = db.execute(
                "SELECT COUNT(*) FROM asset_derivative WHERE source_sha=?", (source_sha,)).fetchone()[0]
            rows = [lazy for lazy in (_decode(row) for row in db.execute(
                """SELECT * FROM asset_derivative WHERE source_sha=?
                   ORDER BY version DESC LIMIT ? OFFSET ?""", (source_sha, limit, offset)))]
        return page_result(rows, total, limit, offset)

    def review(self, derivative_id: str, decision: str, *, reason: str | None = None,
               reviewed_by: str = "local") -> dict:
        if decision not in ("APPROVED", "REJECTED"):
            raise EditingInvalid("decision 只能是 APPROVED 或 REJECTED")
        if decision == "REJECTED" and not (reason or "").strip():
            raise EditingInvalid("拒绝必须填写原因")
        with connect(self.path) as db:
            with write_tx(db):
                row = db.execute("SELECT * FROM asset_derivative WHERE id=?", (derivative_id,)).fetchone()
                if row is None:
                    raise EditingNotFound("成品不存在")
                locking = db.execute(
                    "SELECT 1 FROM editing_publication WHERE derivative_id=? AND status IN (?,?,?)",
                    (derivative_id, *LOCKING_PUBLICATION_STATES)).fetchone()
                if locking is not None:
                    raise EditingConflict("成品正在发布中，不能修改审核状态")
                db.execute(
                    """UPDATE asset_derivative SET review_status=?, review_reason=?,
                       reviewed_at=?, reviewed_by=? WHERE id=?""",
                    (decision, (reason or None), utc_now(), reviewed_by, derivative_id))
                return _decode(db.execute(
                    "SELECT * FROM asset_derivative WHERE id=?", (derivative_id,)).fetchone())
