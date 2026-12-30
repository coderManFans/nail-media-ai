"""加工域仓储共用：连接设置、UTC 时间、规范化 JSON、入参校验与分页。

约定（见 CHG-20261223-001-media-editing/migration/README.md）：
- 时间一律 UTC ISO8601；
- JSON 字段写入规范化 JSON（键排序、紧凑分隔符），保证幂等键稳定；
- sha 为 64 位小写 hex；路径一律相对项目 root，拒绝绝对路径与 `..`；
- 每次连接都设置 `busy_timeout=5000` 与 `foreign_keys=ON`（不依赖库级默认值）。
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SHA_RE = re.compile(r"^[0-9a-f]{64}$")
BUSY_TIMEOUT_MS = 5000
MAX_PAGE = 100


class EditingError(Exception):
    """加工域仓储错误的基类；`code` 供 API 层映射状态码。"""

    code = "EDITING_ERROR"


class EditingInvalid(EditingError):
    """入参不合法（API 映射 422）。"""

    code = "INVALID_PARAMS"


class EditingNotFound(EditingError):
    """资源不存在（API 映射 404）。"""

    code = "NOT_FOUND"


class EditingConflict(EditingError):
    """状态或幂等键冲突（API 映射 409）。"""

    code = "CONFLICT"


class EditingUnavailable(EditingError):
    """依赖能力不可用（模型/Skill 缺失，API 映射 503）。"""

    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def require_sha(value, field: str = "sha") -> str:
    if not isinstance(value, str) or not SHA_RE.fullmatch(value):
        raise EditingInvalid(f"{field} 必须是 64 位小写 hex")
    return value


def require_relative_path(value, field: str = "path") -> str:
    """只接受相对 root 的路径：拒绝绝对路径、`..` 与空路径。"""
    if not isinstance(value, str) or not value.strip():
        raise EditingInvalid(f"{field} 不能为空")
    text = value.replace("\\", "/")
    candidate = Path(text)
    if candidate.is_absolute() or any(part == ".." for part in candidate.parts):
        raise EditingInvalid(f"{field} 必须是 root 内的相对路径")
    return text


def clamp_page(limit, offset) -> tuple[int, int]:
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_PAGE:
        raise EditingInvalid(f"limit 必须在 1..{MAX_PAGE}")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise EditingInvalid("offset 必须 >= 0")
    return limit, offset


def page_result(items: list, total: int, limit: int, offset: int) -> dict:
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@contextmanager
def connect(path, *, readonly: bool = False):
    """连接上下文：写连接由调用方用 `write_tx` 控制事务；读连接走 `mode=ro` URI。"""
    path = Path(path)
    if readonly:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=BUSY_TIMEOUT_MS / 1000)
        db.row_factory = sqlite3.Row
    else:
        db = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        db.execute("PRAGMA foreign_keys=ON")
    try:
        yield db
    finally:
        db.close()


@contextmanager
def write_tx(db: sqlite3.Connection):
    """显式写事务：BEGIN IMMEDIATE 内做版本分配与状态校验，出错整体回滚。"""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
    except BaseException:
        db.execute("ROLLBACK")
        raise
    else:
        db.execute("COMMIT")


def row_to_dict(row) -> dict | None:
    return dict(row) if row is not None else None
