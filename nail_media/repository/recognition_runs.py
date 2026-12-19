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
    error TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS recognition_runs_by_image ON recognition_runs(image_sha, created DESC);
"""


class RunExistsError(RuntimeError):
    """run_id 已存在：append-only 表拒绝覆盖。"""


class RecognitionRuns:
    def __init__(self, path):
        self.path = Path(path)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def ensure(self):
        with self.connect() as db:
            db.executescript(SCHEMA)

    def record(self, record):
        """写入一条运行记录；同 run_id 重复写入视为错误，绝不覆盖。"""
        with self.connect() as db:
            db.executescript(SCHEMA)
            try:
                db.execute(
                    "INSERT INTO recognition_runs"
                    "(run_id,image_sha,model,strategy_version,skill_hash,status,output,issues,error,created)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (record["run_id"], record["image_sha"], record["model"],
                     record["strategy_version"], record["skill_hash"], record["status"],
                     None if record.get("output") is None else json.dumps(record["output"], ensure_ascii=False),
                     json.dumps(record.get("issues", []), ensure_ascii=False),
                     record.get("error"), time.time()))
            except sqlite3.IntegrityError as exc:
                raise RunExistsError(record["run_id"]) from exc
        return record["run_id"]

    def get(self, run_id):
        with self.connect() as db:
            self._ensure_table(db)
            row = db.execute("SELECT * FROM recognition_runs WHERE run_id=?", (run_id,)).fetchone()
        return self._decode(row) if row else None

    def history(self, image_sha, limit=20):
        with self.connect() as db:
            self._ensure_table(db)
            rows = db.execute("SELECT * FROM recognition_runs WHERE image_sha=? ORDER BY created DESC LIMIT ?",
                              (image_sha, int(limit))).fetchall()
        return [self._decode(row) for row in rows]

    @staticmethod
    def _ensure_table(db):
        db.executescript(SCHEMA)

    @staticmethod
    def _decode(row):
        data = dict(row)
        data["output"] = None if data["output"] is None else json.loads(data["output"])
        data["issues"] = json.loads(data["issues"] or "[]")
        return data