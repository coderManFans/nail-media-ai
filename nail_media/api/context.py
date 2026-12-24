"""API 运行时上下文：把 root / 锁 / 后台作业 / 数据库访问集中一处，供各路由复用。"""
import json
import os
import sqlite3
from pathlib import Path
from threading import Lock

from fastapi import HTTPException

from nail_media.repository.task_store import TaskStore
from nail_media.repository.scheduler_control import SchedulerControl
from nail_media.service.search.visual_search import Encoder, search, DEFAULT_MODEL, DEFAULT_WEIGHTS
from nail_media.task.local_jobs import Jobs
from nail_media.task.scheduler_jobs import SchedulerJobs

ALLOWED_ORIGINS = (
    'http://127.0.0.1:5173', 'http://localhost:5173',
    'http://127.0.0.1:5174', 'http://localhost:5174',
    'http://127.0.0.1:8000',
)


class ApiContext:
    """请求之间共享的只读/受控状态。"""

    def __init__(self, root: Path):
        self.root = root
        self.lock = Lock()
        self.jobs = Jobs(root)
        self.scheduler_jobs = SchedulerJobs(root)
        self.identity = DEFAULT_MODEL + ":" + DEFAULT_WEIGHTS + ":v1"
        self._encoder = None

    def encoder(self) -> Encoder:
        if self._encoder is None:
            self._encoder = Encoder()
        return self._encoder

    def db(self):
        path = self.root / "catalog.sqlite3"
        if not path.is_file():
            raise HTTPException(503, "Catalog not initialized")
        return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)

    def check_write(self, request) -> None:
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES') != '1' or request.headers.get('origin') not in ALLOWED_ORIGINS:
            raise HTTPException(403, 'Local writes disabled or invalid origin')

    def collection_tasks(self):
        from nail_media.task import collection_admin
        tasks = collection_admin.read()['tasks']
        path = self.root / 'collection-tasks.sqlite3'
        states = {t['id']: t for t in TaskStore(path).rows()} if path.exists() else {}
        return [{**t, "execution": states.get(t['id'], {})} for t in tasks]

    def scheduler_status(self):
        control = SchedulerControl(self.root)
        import fcntl
        with (self.root / 'scheduler-worker.lock').open('a') as worker:
            try:
                fcntl.flock(worker, fcntl.LOCK_EX | fcntl.LOCK_NB)
                active = False
            except BlockingIOError:
                active = True
        return {'enabled': control.enabled(), 'worker_active': active}

    def retrieve(self, query, limit, color, style, shape, include_unreviewed, image_text=None):
        try:
            return search(self.root, self.identity, query, limit=limit, color=color,
                          style=style, shape=shape, eligible_only=not include_unreviewed,
                          image_text=image_text)
        except sqlite3.OperationalError:
            raise HTTPException(503, "Search index not initialized")