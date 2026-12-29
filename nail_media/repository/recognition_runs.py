"""V3 识别运行记录（append-only）。

只新增 `recognition_runs` 表，不改动任何既有业务表；不提供 update/delete，
保证历史识别结果可追溯、可回滚（D-NR-08）。
"""
import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS recognition_runs (
    run_id TEXT PRIMARY KEY,
    image_sha TEXT NOT NULL,
    model TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    skill_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    output TEXT,
    issues TEXT NOT NULL DEFAULT '[]',
    flags TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS recognition_runs_by_image ON recognition_runs(image_sha, created DESC);

-- 人工复核结果同样 append-only：一条 run 可被多次复核，最新一条为准。
CREATE TABLE IF NOT EXISTS recognition_reviews (
    review_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    nail_shape TEXT,
    nail_length TEXT,
    note TEXT,
    reviewer TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS recognition_reviews_by_run ON recognition_reviews(run_id, created DESC);
"""

DECISIONS = ("accepted", "corrected", "rejected")
# 待复核条件：运行失败、需审核，或甲型/甲长为未知，且尚无复核记录。
PENDING_WHERE = """
    r.status IN ('review', 'failed')
    OR json_extract(r.output, '$.nail_shape') = '未知'
    OR json_extract(r.output, '$.nail_length') = '未知'
"""


# 每个素材只取最近一次识别（created 相同则用 rowid 兜底，保证结果确定）。
LATEST_RUN = """
    SELECT r.* FROM recognition_runs r
    WHERE r.rowid = (SELECT x.rowid FROM recognition_runs x
                     WHERE x.image_sha = r.image_sha
                     ORDER BY x.created DESC, x.rowid DESC LIMIT 1)
"""

# 进程级建表标记：同一个库只跑一次 DDL，后续只做一次存在性探测。
_READY: set = set()


class RunExistsError(RuntimeError):
    """run_id 已存在：append-only 表拒绝覆盖。"""


class RecognitionRuns:
    def __init__(self, path):
        self.path = Path(path)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        self._ensure_schema(db)
        return db

    def _ensure_schema(self, db):
        """首次使用才建表；已建过则只做一次轻量存在性检查。"""
        key = str(self.path.resolve())
        if key in _READY:
            found = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name IN "
                "('recognition_runs','recognition_reviews') LIMIT 1").fetchone()
            if found:
                return
            _READY.discard(key)
        db.executescript(SCHEMA)
        self._add_missing_columns(db)
        _READY.add(key)

    @staticmethod
    def _add_missing_columns(db):
        """老库补列：`flags` 是后加的审计字段，缺了就补，已经有就跳过。"""
        try:
            columns = {row[1] for row in db.execute("PRAGMA table_info(recognition_runs)")}
        except sqlite3.Error:
            return
        if "flags" not in columns:
            try:
                db.execute("ALTER TABLE recognition_runs ADD COLUMN flags TEXT NOT NULL DEFAULT '[]'")
            except sqlite3.OperationalError:
                pass

    def ensure(self):
        with self.connect() as db:
            pass

    def record(self, record):
        """写入一条运行记录；同 run_id 重复写入视为错误，绝不覆盖。"""
        with self.connect() as db:
            try:
                db.execute(
                    "INSERT INTO recognition_runs"
                    "(run_id,image_sha,model,strategy_version,skill_hash,status,output,issues,"
                    "flags,error,created)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (record["run_id"], record["image_sha"], record["model"],
                     record["strategy_version"], record["skill_hash"], record["status"],
                     None if record.get("output") is None else json.dumps(record["output"], ensure_ascii=False),
                     json.dumps(record.get("issues", []), ensure_ascii=False),
                     json.dumps(record.get("flags", []), ensure_ascii=False),
                     record.get("error"), time.time()))
            except sqlite3.IntegrityError as exc:
                raise RunExistsError(record["run_id"]) from exc
        return record["run_id"]

    def get(self, run_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM recognition_runs WHERE run_id=?", (run_id,)).fetchone()
        return self._decode(row) if row else None

    def history(self, image_sha, limit=20):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM recognition_runs WHERE image_sha=? ORDER BY created DESC LIMIT ?",
                              (image_sha, int(limit))).fetchall()
        return [self._decode(row) for row in rows]

    def record_review(self, review):
        """追加一条复核记录；不修改既有记录，也不改 run 本身。"""
        if review["decision"] not in DECISIONS:
            raise ValueError("非法复核结论：" + str(review["decision"]))
        with self.connect() as db:
            db.execute("INSERT INTO recognition_reviews"
                       "(review_id,run_id,decision,nail_shape,nail_length,note,reviewer,created)"
                       " VALUES (?,?,?,?,?,?,?,?)",
                       (review["review_id"], review["run_id"], review["decision"],
                        review.get("nail_shape"), review.get("nail_length"),
                        review.get("note"), review.get("reviewer"), time.time()))
        return review["review_id"]

    def latest_review(self, run_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM recognition_reviews WHERE run_id=? "
                             "ORDER BY created DESC, review_id DESC LIMIT 1", (run_id,)).fetchone()
        return dict(row) if row else None

    def reviews(self, run_id):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM recognition_reviews WHERE run_id=? "
                              "ORDER BY created DESC, review_id DESC", (run_id,)).fetchall()
        return [dict(row) for row in rows]

    def pending(self, limit=20, offset=0):
        """待复核队列：每个素材只看最近一次识别，避免同一张图反复进队列。

        规则（防止重复复核）：
        - 同一素材多次识别只保留最新一条（更新的一律视为最新结论）；
        - 最新一条若已复核，该素材整体离开队列，旧结果不会被重新翻出来；
        - 最新一条若是失败/待审核/结果为未知，才进队列。
        """
        with self.connect() as db:
            total = db.execute("WITH latest AS (" + LATEST_RUN + ") "
                               "SELECT COUNT(*) FROM latest r WHERE (" + PENDING_WHERE +
                               ") AND NOT EXISTS (SELECT 1 FROM recognition_reviews v WHERE v.run_id=r.run_id)"
                               ).fetchone()[0]
            rows = db.execute("WITH latest AS (" + LATEST_RUN + ") "
                              "SELECT r.* FROM latest r WHERE (" + PENDING_WHERE +
                              ") AND NOT EXISTS (SELECT 1 FROM recognition_reviews v WHERE v.run_id=r.run_id)"
                              " ORDER BY r.created ASC LIMIT ? OFFSET ?",
                              (int(limit), int(offset))).fetchall()
        return {"total": total, "items": [self._decode(row) for row in rows]}

    @staticmethod
    def _decode(row):
        data = dict(row)
        data["output"] = None if data["output"] is None else json.loads(data["output"])
        data["issues"] = json.loads(data["issues"] or "[]")
        data["flags"] = json.loads(data.get("flags") or "[]")
        return data