"""发布 journal（editing_publication）仓储。

用途：记录"哪个成品替换了哪个作品的哪张图"，发布中断或远端成功本地失败时据此对账
（`RECONCILIATION_REQUIRED`）。第一期只做本地 journal 与状态流转，真实云端写在 E07。
"""
from __future__ import annotations

import uuid

from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    clamp_page,
    connect,
    page_result,
    require_relative_path,
    utc_now,
    write_tx,
)

PUBLICATION_STATES = ("PREPARED", "UPLOADED", "PUBLISHED", "FAILED",
                      "RECONCILIATION_REQUIRED", "ROLLED_BACK")
ALLOWED_TRANSITIONS = {
    "PREPARED": {"UPLOADED", "FAILED", "RECONCILIATION_REQUIRED"},
    "UPLOADED": {"PUBLISHED", "FAILED", "RECONCILIATION_REQUIRED"},
    "PUBLISHED": {"ROLLED_BACK", "RECONCILIATION_REQUIRED"},
    "RECONCILIATION_REQUIRED": {"PUBLISHED", "ROLLED_BACK", "FAILED"},
    "FAILED": {"PREPARED", "ROLLED_BACK"},
    "ROLLED_BACK": set(),
}


class EditingPublications:
    def __init__(self, path):
        self.path = path

    def create(self, derivative_id: str, work_id: str, slot: int, *, old_url: str, new_url: str,
               object_key: str, expected_manifest_sha: str, backup_path: str) -> dict:
        if not work_id.startswith("cloud_"):
            raise EditingInvalid("work_id 必须是 cloud_ 前缀的既有作品 ID")
        if slot < 0:
            raise EditingInvalid("slot 必须 >= 0")
        require_relative_path(object_key, "object_key")
        require_relative_path(backup_path, "backup_path")
        if not old_url.startswith("https://") or not new_url.startswith("https://"):
            raise EditingInvalid("old_url/new_url 必须是 https 地址")
        publication_id = uuid.uuid4().hex
        stamp = utc_now()
        with connect(self.path) as db:
            with write_tx(db):
                if db.execute("SELECT 1 FROM asset_derivative WHERE id=?", (derivative_id,)).fetchone() is None:
                    raise EditingNotFound("成品不存在")
                db.execute(
                    """INSERT INTO editing_publication
                       (id, derivative_id, work_id, slot, status, old_url, new_url, object_key,
                        expected_manifest_sha, backup_path, created_at, updated_at)
                       VALUES (?,?,?,?,'PREPARED',?,?,?,?,?,?,?)""",
                    (publication_id, derivative_id, work_id, slot, old_url, new_url, object_key,
                     expected_manifest_sha, backup_path, stamp, stamp))
                return dict(db.execute("SELECT * FROM editing_publication WHERE id=?",
                                       (publication_id,)).fetchone())

    def update_status(self, publication_id: str, status: str, *, error_code: str | None = None) -> dict:
        if status not in PUBLICATION_STATES:
            raise EditingInvalid("未知发布状态")
        with connect(self.path) as db:
            with write_tx(db):
                row = db.execute("SELECT * FROM editing_publication WHERE id=?",
                                 (publication_id,)).fetchone()
                if row is None:
                    raise EditingNotFound("发布记录不存在")
                if status != row["status"] and status not in ALLOWED_TRANSITIONS[row["status"]]:
                    raise EditingConflict(f"发布状态 {row['status']} 不能转为 {status}")
                db.execute(
                    "UPDATE editing_publication SET status=?, error_code=?, updated_at=? WHERE id=?",
                    (status, error_code, utc_now(), publication_id))
                return dict(db.execute("SELECT * FROM editing_publication WHERE id=?",
                                       (publication_id,)).fetchone())

    def get(self, publication_id: str) -> dict:
        with connect(self.path, readonly=True) as db:
            row = db.execute("SELECT * FROM editing_publication WHERE id=?",
                             (publication_id,)).fetchone()
        if row is None:
            raise EditingNotFound("发布记录不存在")
        return dict(row)

    def by_derivative(self, derivative_id: str) -> list[dict]:
        with connect(self.path, readonly=True) as db:
            return [dict(row) for row in db.execute(
                """SELECT * FROM editing_publication WHERE derivative_id=?
                   ORDER BY created_at DESC, id DESC""", (derivative_id,))]

    def by_work(self, work_id: str) -> list[dict]:
        with connect(self.path, readonly=True) as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM editing_publication WHERE work_id=? ORDER BY created_at DESC, id DESC",
                (work_id,))]

    def list(self, *, limit: int = 20, offset: int = 0, status: str | None = None) -> dict:
        limit, offset = clamp_page(limit, offset)
        where, args = "", ()
        if status is not None:
            if status not in PUBLICATION_STATES:
                raise EditingInvalid("未知发布状态")
            where, args = " WHERE status=?", (status,)
        with connect(self.path, readonly=True) as db:
            total = db.execute(f"SELECT COUNT(*) FROM editing_publication{where}", args).fetchone()[0]
            rows = [dict(row) for row in db.execute(
                f"""SELECT * FROM editing_publication{where}
                    ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?""", (*args, limit, offset))]
        return page_result(rows, total, limit, offset)
