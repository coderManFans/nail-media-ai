import sqlite3
import time
import warnings
from pathlib import Path

class TaskStore:
    """Persistent, single-worker task scheduler.

    A RUNNING claim is never reclaimed based on elapsed time alone.
    Start with one service process per database.
    """
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path, timeout=30) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS task_state (
                id TEXT PRIMARY KEY, status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                next_at REAL NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL DEFAULT 0)""")

    def register(self, tasks):
        with sqlite3.connect(self.path, timeout=30) as db:
            db.executemany(
                "INSERT OR IGNORE INTO task_state(id,status) VALUES (?, 'pending')",
                [(t["id"],) for t in tasks],
            )

    def recover(self, stale_after=3600, now=None):
        """**已弃用**的兼容入口：时间不能证明 worker 已退出，所以永远不恢复任何任务。

        唯一合法的恢复入口是 `recover_exclusive()`：调用方必须先持有生产锁，
        确认没有 worker 在跑，才能把 running 标记为 blocked、把 cancelling 标记为 cancelled。
        """
        if stale_after <= 0:
            raise ValueError("stale_after must be positive")
        warnings.warn("TaskStore.recover() is deprecated; use recover_exclusive() while holding "
                      "the production lock", DeprecationWarning, stacklevel=2)
        return 0

    def claim(self, task_id, now=None, *, scheduled=False):
        now = time.time() if now is None else now
        with sqlite3.connect(self.path, timeout=30) as db:
            gate = " AND EXISTS (SELECT 1 FROM scheduler_control WHERE id=1 AND enabled=1)" if scheduled else ""
            cur = db.execute("""UPDATE task_state SET status='running',
                attempts=attempts+1, updated_at=? WHERE id=? AND
                status IN ('pending','retry_wait','success','empty_or_filtered')
                AND next_at<=?""" + gate, (now, task_id, now))
            return cur.rowcount == 1

    def finish(self, task_id, status, interval_hours, now=None):
        now = time.time() if now is None else now
        with sqlite3.connect(self.path, timeout=30) as db:
            row = db.execute(
                "SELECT attempts FROM task_state WHERE id=? AND status='running'",
                (task_id,),
            ).fetchone()
            if not row:
                raise ValueError("Task not running")
            attempts = row[0]
            if status in ("success", "empty_or_filtered"):
                state, delay, attempts = status, max(1, interval_hours)*3600, 0
            elif status in ("blocked", "unconfigured"):
                state, delay = status, 0
            elif attempts < 3:
                state, delay = "retry_wait", 60 * 2**(attempts-1)
            else:
                state, delay = "failed", 0
            changed = db.execute("""UPDATE task_state
                SET status=?, next_at=?, attempts=?, updated_at=?
                WHERE id=? AND status='running'""", (state, now+delay, attempts, now, task_id))
            if changed.rowcount != 1:
                raise ValueError("Task no longer running")

    def heartbeat(self, task_id, now=None):
        now = time.time() if now is None else now
        with sqlite3.connect(self.path, timeout=30) as db:
            return db.execute("UPDATE task_state SET updated_at=? WHERE id=? AND status='running'", (now, task_id)).rowcount

    def recover_exclusive(self):
        """Caller must hold the shared production lock; no active worker may exist."""
        with sqlite3.connect(self.path, timeout=30) as db:
            cancelled = db.execute("UPDATE task_state SET status='cancelled',next_at=0,updated_at=? WHERE status='cancelling'", (time.time(),)).rowcount
            return cancelled + db.execute("UPDATE task_state SET status='blocked', next_at=0, updated_at=? WHERE status='running'", (time.time(),)).rowcount

    def prepare_manual(self, task_id):
        with sqlite3.connect(self.path, timeout=30) as db:
            return db.execute("UPDATE task_state SET status='pending',next_at=0,attempts=0 WHERE id=? AND status NOT IN ('running','cancelling','cancelled')", (task_id,)).rowcount == 1

    def request_cancel(self, task_id):
        with sqlite3.connect(self.path, timeout=30) as db:
            return db.execute("UPDATE task_state SET status='cancelling',updated_at=? WHERE id=? AND status IN ('running','pending','retry_wait','success','empty_or_filtered','blocked','failed','unconfigured')", (time.time(),task_id)).rowcount == 1

    def reset(self, task_id):
        with sqlite3.connect(self.path, timeout=30) as db:
            return db.execute("""UPDATE task_state
                SET status='pending', attempts=0, next_at=0
                WHERE id=? AND status IN
                ('failed','blocked','unconfigured','empty_or_filtered','cancelled')""",
                (task_id,)).rowcount

    def rows(self):
        with sqlite3.connect(self.path, timeout=30) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(
                "SELECT * FROM task_state ORDER BY id"
            )]
