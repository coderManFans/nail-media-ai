"""Durable processing checkpoints, independent of collection retries."""
import json
import sqlite3
import time
from pathlib import Path

class ProcessingRuns:
    def __init__(self, root):
        self.path = Path(root)/"task-runs.sqlite3"
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS processing_runs (
                    id TEXT PRIMARY KEY, config TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_run_stages (
                    run_id TEXT NOT NULL REFERENCES processing_runs(id),
                    stage TEXT NOT NULL, position INTEGER NOT NULL,
                    status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    payload TEXT NOT NULL DEFAULT '{}',
                    PRIMARY KEY(run_id,stage)
                );
            """)

    def connect(self):
        db = sqlite3.connect(self.path,timeout=30)
        db.execute("PRAGMA foreign_keys=ON")
        db.row_factory = sqlite3.Row
        return db

    def create(self, run_id, task, names):
        config = json.dumps({"limit":min(20,task["limit"]),"postprocess":names},sort_keys=True)
        with self.connect() as db:
            db.execute("INSERT INTO processing_runs VALUES (?,?,?)",(run_id,config,time.time()))
            db.executemany("INSERT INTO task_run_stages(run_id,stage,position,status) VALUES (?,?,?,'pending')",
                           [(run_id,name,i) for i,name in enumerate(names)])

    def config(self, run_id):
        with self.connect() as db:
            row = db.execute("SELECT config FROM processing_runs WHERE id=?",(run_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown processing run")
            return json.loads(row[0])

    def rows(self, run_id):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM task_run_stages WHERE run_id=? ORDER BY position",(run_id,))]

    def begin(self, run_id, stage):
        with self.connect() as db:
            changed = db.execute("UPDATE task_run_stages SET status='running',attempts=attempts+1 WHERE run_id=? AND stage=? AND status IN ('pending','failed','running')",(run_id,stage)).rowcount
            if changed != 1:
                raise ValueError("Stage unavailable")

    def finish(self, run_id, stage, result):
        with self.connect() as db:
            changed = db.execute("UPDATE task_run_stages SET status=?,payload=? WHERE run_id=? AND stage=? AND status='running'",
                                 (result["status"],json.dumps(result,ensure_ascii=False),run_id,stage)).rowcount
            if changed != 1:
                raise ValueError("Stage not running")
