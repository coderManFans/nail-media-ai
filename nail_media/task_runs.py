"""Durable execution history; independent of periodic task scheduling."""
import json
import sqlite3
import time
import uuid
from pathlib import Path

class TaskRuns:
    def __init__(self, root):
        self.path = Path(root) / "task-runs.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS task_runs (
                    id TEXT PRIMARY KEY, task_id TEXT NOT NULL, state TEXT NOT NULL,
                    started REAL NOT NULL, ended REAL, payload TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS task_run_attempts (
                    run_id TEXT NOT NULL REFERENCES task_runs(id), attempt INTEGER NOT NULL,
                    started REAL NOT NULL, ended REAL NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(run_id,attempt)
                );
                CREATE TABLE IF NOT EXISTS task_run_config (
                    run_id TEXT PRIMARY KEY REFERENCES task_runs(id), snapshot TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS task_runs_task ON task_runs(task_id,started);
            """)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.execute("PRAGMA foreign_keys=ON")
        db.row_factory = sqlite3.Row
        return db

    def start(self, task_id, task=None):
        run_id = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO task_runs(id,task_id,state,started) VALUES (?,?,'running',?)",
                       (run_id,task_id,time.time()))
            if task is not None:
                snapshot = {k: task[k] for k in ("id","name","platform","keyword","limit","mode","interval_hours","scheduled","enabled","postprocess") if k in task}
                db.execute("INSERT INTO task_run_config VALUES (?,?)",(run_id,json.dumps(snapshot,ensure_ascii=False)))
        return run_id

    def attempt(self, run_id, number, started, payload):
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM task_runs WHERE id=? AND state='running'",(run_id,)).fetchone():
                raise ValueError("Run not active")
            db.execute("INSERT INTO task_run_attempts VALUES (?,?,?,?,?)",
                       (run_id,number,started,time.time(),json.dumps(payload,ensure_ascii=False)))

    def finish(self, run_id, state, payload=None):
        if state not in {"success","failed","blocked","cancelled","empty_or_filtered"}:
            raise ValueError("Invalid terminal state")
        with self.connect() as db:
            changed = db.execute("UPDATE task_runs SET state=?,ended=?,payload=? WHERE id=? AND state='running'",
                                 (state,time.time(),json.dumps(payload or {},ensure_ascii=False),run_id)).rowcount
            if changed != 1:
                raise ValueError("Run not active")

    def request_task_cancel(self, task_id):
        with self.connect() as db:
            return db.execute("UPDATE task_runs SET state='cancelling' WHERE task_id=? AND state='running'", (task_id,)).rowcount

    def request_cancel(self, run_id):
        with self.connect() as db:
            return db.execute("UPDATE task_runs SET state='cancelling' WHERE id=? AND state='running'", (run_id,)).rowcount == 1

    def confirm_cancel_exclusive(self, run_id):
        """Only call after acquiring the production lock and confirming worker exit."""
        with self.connect() as db:
            return db.execute("UPDATE task_runs SET state='cancelled',ended=? WHERE id=? AND state='cancelling'", (time.time(),run_id)).rowcount == 1

    def recover_exclusive(self):
        """Caller holds production lock; interrupted runs are never retried automatically."""
        with self.connect() as db:
            cancelled = db.execute("UPDATE task_runs SET state='cancelled',ended=? WHERE state='cancelling'", (time.time(),)).rowcount
            return cancelled + db.execute("UPDATE task_runs SET state='blocked',ended=?,payload=? WHERE state='running'",
                              (time.time(),json.dumps({"reason":"interrupted"}))).rowcount

    def get(self, run_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM task_runs WHERE id=?",(run_id,)).fetchone()
            if row is None:
                return None
            result = dict(row)
            result["payload"] = json.loads(result["payload"])
            snapshot = db.execute("SELECT snapshot FROM task_run_config WHERE run_id=?",(run_id,)).fetchone()
            result["config_snapshot"] = json.loads(snapshot[0]) if snapshot else None
            result["attempts"] = []
            for item in db.execute("SELECT * FROM task_run_attempts WHERE run_id=? ORDER BY attempt",(run_id,)):
                attempt = dict(item)
                attempt["payload"] = json.loads(attempt["payload"])
                result["attempts"].append(attempt)
            return result

    def list(self, limit=20, offset=0, task_id=None):
        where = " WHERE task_id=?" if task_id else ""
        args = (task_id,) if task_id else ()
        with self.connect() as db:
            total = db.execute("SELECT COUNT(*) FROM task_runs"+where,args).fetchone()[0]
            rows = db.execute("SELECT * FROM task_runs"+where+" ORDER BY started DESC,id DESC LIMIT ? OFFSET ?",(*args,limit,offset))
            return {"total":total,"items":[{**dict(row),"payload":json.loads(row["payload"])} for row in rows]}

    def update_processing(self, run_id, results):
        """Preserve collection attempts; update only the processing outcome."""
        with self.connect() as db:
            row=db.execute("SELECT state,payload FROM task_runs WHERE id=?",(run_id,)).fetchone()
            if row is None:
                return
            if row["state"] not in ("failed","blocked","success","empty_or_filtered"):
                raise ValueError("Run cannot resume processing")
            payload=json.loads(row["payload"])
            payload["processing"]=results
            payload["processing_recovered_at"]=time.time()
            failed=any(s["status"]!="success" for s in results)
            state="failed" if failed else ("empty_or_filtered" if payload.get("status")=="empty_or_filtered" else "success")
            db.execute("UPDATE task_runs SET state=?,ended=?,payload=? WHERE id=?",(state,time.time(),json.dumps(payload,ensure_ascii=False),run_id))
