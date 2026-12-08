"""Persistent desired scheduler state and atomic claim gate."""
import sqlite3
from pathlib import Path

class SchedulerControl:
    def __init__(self, root):
        self.path = Path(root)/"collection-tasks.sqlite3"
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(self.path,timeout=30) as db:
            db.execute("CREATE TABLE IF NOT EXISTS scheduler_control (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO scheduler_control VALUES (1,0)")

    def set_enabled(self, enabled):
        with sqlite3.connect(self.path,timeout=30) as db:
            db.execute("UPDATE scheduler_control SET enabled=? WHERE id=1",(int(enabled),))

    def enabled(self):
        with sqlite3.connect(self.path,timeout=30) as db:
            return bool(db.execute("SELECT enabled FROM scheduler_control WHERE id=1").fetchone()[0])
