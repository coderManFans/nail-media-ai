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

DEFAULT_ALLOWED_ORIGINS = (
    'http://127.0.0.1:5173', 'http://localhost:5173',
    'http://127.0.0.1:5174', 'http://localhost:5174',
    'http://127.0.0.1:8000',
    # DEPLOY-BR-001：Docker 演示入口（Nginx 18080）
    'http://127.0.0.1:18080', 'http://localhost:18080',
)
# 保留旧导出名，实际校验走 allowed_origins()（支持环境变量扩展白名单）
ALLOWED_ORIGINS = DEFAULT_ALLOWED_ORIGINS
ENV_ALLOWED_ORIGINS = 'NAIL_MEDIA_ALLOWED_ORIGINS'
ENV_DEMO_MODE = 'NAIL_MEDIA_DEMO_MODE'


def allowed_origins() -> tuple[str, ...]:
    """默认白名单 + `NAIL_MEDIA_ALLOWED_ORIGINS`（逗号分隔）扩展，保持顺序去重。"""
    extra = [item.strip() for item in os.environ.get(ENV_ALLOWED_ORIGINS, '').split(',') if item.strip()]
    return tuple(dict.fromkeys([*DEFAULT_ALLOWED_ORIGINS, *extra]))


def demo_mode() -> bool:
    """DEPLOY-BR-004：演示模式关闭云端写入与外部互动同步（采集/打标等本地流程可用）。"""
    return os.environ.get(ENV_DEMO_MODE) == '1'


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
            try:
                self._encoder = Encoder()
            except Exception as exc:  # 缺依赖或权重不可用：给结构化中文 503，不抛 500
                raise HTTPException(503, "语义检索模型不可用：当前环境未安装或无法加载视觉编码模型，"
                                         "请改用颜色/款式/甲型/图片文字条件检索") from exc
        return self._encoder

    def db(self):
        path = self.root / "catalog.sqlite3"
        if not path.is_file():
            raise HTTPException(503, "Catalog not initialized")
        return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)

    def check_write(self, request) -> None:
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES') != '1' or request.headers.get('origin') not in allowed_origins():
            raise HTTPException(403, 'Local writes disabled or invalid origin')

    def block_in_demo(self, action: str) -> None:
        """演示模式下禁用云端写入 / 互动同步等外部副作用入口。"""
        if demo_mode():
            raise HTTPException(403, f"演示模式已禁用{action}：仅使用本地演示数据，不开启真实采集与云端写入")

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