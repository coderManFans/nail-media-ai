"""Local read-only media API. Bind to loopback unless protected by authentication.

组合根：这里只负责装配上下文与路由，具体路径处理在各 `api/routers/*` 模块。
导入路径 `nail_media.api:app`（Dockerfile/uvicorn）保持不变。
"""
import os
from pathlib import Path

from fastapi import FastAPI

from nail_media.api.context import ApiContext
from nail_media.api.routers import ai_status, assets, cloud, collection, content_type_review, dictionary, editing, interactions, jobs, local_purge, recognition, review, search
from nail_media.api.schemas import (  # noqa: F401  (对外导出，测试与前端契约共用)
    CollectionEdit,
    CollectionTask,
    DictionaryEdit,
    JobInput,
    SchedulerStart,
)

ROUTERS = (jobs, review, collection, dictionary, assets, search, recognition, cloud, interactions,
           editing, local_purge, content_type_review, ai_status)




def create_app(root=None):
    root = Path(root or os.environ.get("NAIL_MEDIA_ROOT", "runtime/media-library")).resolve()
    app = FastAPI(title="Nail Media AI")
    ctx = ApiContext(root)
    app.state.ctx = ctx
    for module in ROUTERS:
        module.register(app, ctx)
    return app


app = create_app()