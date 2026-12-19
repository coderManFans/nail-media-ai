"""HTTP 契约层：FastAPI 应用与路由。

- `uvicorn nail_media.api:app` 保持可用（生产 Dockerfile 依赖该导入路径）
- 实现位于 `nail_media.api.application`，避免 `api.app` 属性名与实例名互相遮蔽
"""
from .application import app, create_app

__all__ = ["app", "create_app"]
