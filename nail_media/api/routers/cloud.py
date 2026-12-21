"""云端上传路由：只读状态 + 受控上传（写保护 + 显式授权 + limit）。

复用 CHG-001 的 export_manifest / cos_uploader；凭证只从环境变量读取，
状态接口绝不回传密钥值（CLOUD-BR-001/002/003）。
"""
import os

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from nail_media.service.cloud.export_manifest import load_manifest_rows
from nail_media.tool.cloud.cos_uploader import (
    REQUIRED_ENV,
    UploaderConfig,
    UploadResult,
    upload_manifest,
)


class CloudUploadInput(BaseModel):
    dry_run: bool = True
    confirm_authorized: bool = False
    limit: int = Field(default=10, ge=1, le=500)


# 说明：load_manifest_rows / run_upload 均为模块级名字，测试用 monkeypatch
# 替换 cloud.load_manifest_rows / cloud.run_upload 即可，避免真实凭证/网络。


def _paths(ctx) -> tuple[str, str]:
    db = str(ctx.root / "catalog.sqlite3")
    image_dir = str(ctx.root / "images")
    return db, image_dir


def _credentials_configured() -> bool:
    return all(os.environ.get(k) for k in REQUIRED_ENV)


def run_upload(rows: list[dict], config: UploaderConfig) -> UploadResult:
    """对 rows 应用 limit 后调用上传器。dry-run / 真实上传由 config.dry_run 决定。"""
    limited = rows[: config.limit] if config.limit else rows
    result = upload_manifest(limited, client=_build_client(), config=config)
    return result


def _build_client():
    from nail_media.tool.cloud.cos_uploader import load_credentials_from_env, make_cos_client
    return make_cos_client(load_credentials_from_env())


def register(app: FastAPI, ctx) -> None:
    @app.get("/api/cloud/status")
    def cloud_status():
        db, image_dir = _paths(ctx)
        try:
            rows = load_manifest_rows(db, image_dir)
            eligible = len(rows)
        except FileNotFoundError:
            eligible = 0
        return {
            "configured": _credentials_configured(),
            "eligible_count": eligible,
            "required_env": list(REQUIRED_ENV),
        }

    @app.post("/api/cloud/upload")
    def cloud_upload(body: CloudUploadInput, request: Request):
        # 真实上传必须过写保护 + 显式授权；dry-run 是只读探测，不要求写权限。
        if not body.dry_run:
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise HTTPException(403, "真实上传需显式确认已授权")
        db, image_dir = _paths(ctx)
        rows = load_manifest_rows(db, image_dir)
        config = UploaderConfig(dry_run=body.dry_run, limit=body.limit)
        result = run_upload(rows, config)
        return {
            "dry_run": body.dry_run,
            "uploaded": result.uploaded,
            "skipped": result.skipped,
            "would_upload": result.would_upload,
            "failed": result.failed,
        }
