"""云端上传路由：只读状态 + 受控上传（写保护 + 显式授权 + limit）。

复用 CHG-001 的 export_manifest / cos_uploader；凭证只从环境变量读取，
状态接口绝不回传密钥值（CLOUD-BR-001/002/003）。
"""
import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from nail_media.service.cloud.export_manifest import load_manifest_rows
from nail_media.service.cloud.works_manifest import (
    build_works_payload,
    load_source_works,
    publish_works,
    remove_works_by_sha,
    sha_from_image_url,
)
from nail_media.tool.cloud.cos_uploader import (
    REQUIRED_ENV,
    DeleteConfig,
    DeleteResult,
    UploaderConfig,
    UploadResult,
    delete_keys,
    diff_orphan_keys,
    upload_manifest,
)


class CloudUploadInput(BaseModel):
    dry_run: bool = True
    confirm_authorized: bool = False
    limit: int = Field(default=10, ge=1, le=500)


class CloudDeleteInput(BaseModel):
    keys: list[str] = Field(default_factory=list, max_length=500)
    dry_run: bool = True
    confirm_authorized: bool = False
    limit: int = Field(default=0, ge=0, le=500)
    # SYNC-BR-001：默认 false 向后兼容，true 时删除成功后联动下架作品清单
    sync_manifest: bool = False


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


PREFIX = "nails/"


def list_remote_keys(prefix: str = PREFIX) -> list[str]:
    """列举云端对象 key。测试用 monkeypatch 替换，避免真实网络。"""
    return _build_client().list_keys(prefix)


def run_delete(keys: list[str], config: DeleteConfig) -> DeleteResult:
    """执行删除。测试用 monkeypatch 替换，避免真实网络。"""
    return delete_keys(keys, _build_client(), config)


def _source_path() -> Path:
    """权威源 works-source.json 路径（项目根/config 下，与 CLI 一致）。"""
    return Path(__file__).resolve().parents[3] / "config" / "works-source.json"


def run_manifest_sync(keys: list[str], *, authorized: bool, dry_run: bool) -> dict:
    """SYNC-BR-002/003：删除成功后按 key 的 sha 从权威源剔除作品并重新发布 works.json。

    - dry-run：只返回预览数，不写源文件、不写云端。
    - 真实：写回权威源并发布 meta/works.json（发布自身再次校验 authorized）。
    - 只按传入 keys（调用方已排除 failed/rejected）的 sha 剔除。
    测试用 monkeypatch 替换，避免真实文件/网络。
    """
    shas = [s for k in keys if (s := sha_from_image_url(k)) is not None]
    source_path = _source_path()
    source_works = load_source_works(str(source_path))
    kept, removed = remove_works_by_sha(source_works, shas)
    if dry_run:
        return {
            "dry_run": True,
            "would_remove_works": removed,
            "remaining_works": len(kept),
        }
    payload = build_works_payload(kept)
    source_path.write_text(json.dumps(kept, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pub = publish_works(_build_client(), payload, "meta/works.json",
                        authorized=authorized, dry_run=False)
    return {"dry_run": False, "removed_works": removed, "remaining_works": len(kept), **pub}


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

    @app.get("/api/cloud/objects")
    def cloud_objects():
        """只读：列出云端对象并标注孤儿（云端有而合格清单无）。不回传任何凭证。"""
        if not _credentials_configured():
            return {
                "configured": False,
                "objects": [],
                "total": 0,
                "orphan_count": 0,
                "hint": "尚未配置 COS 凭证，无法列举云端对象",
            }
        remote = list_remote_keys(PREFIX)
        db, image_dir = _paths(ctx)
        try:
            rows = load_manifest_rows(db, image_dir, PREFIX)
            manifest_keys = [r["cloud_key"] for r in rows]
        except FileNotFoundError:
            manifest_keys = []
        orphans = set(diff_orphan_keys(remote, manifest_keys))
        objects = [
            {"key": k, "sha256": k.rsplit("/", 1)[-1].rsplit(".", 1)[0], "orphan": k in orphans}
            for k in remote
        ]
        return {
            "configured": True,
            "objects": objects,
            "total": len(objects),
            "orphan_count": len(orphans),
        }

    @app.post("/api/cloud/delete")
    def cloud_delete(body: CloudDeleteInput, request: Request):
        # 真实删除必须过写保护 + 显式授权；dry-run 是只读探测，不要求写权限。
        if not body.dry_run:
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise HTTPException(403, "真实删除需显式确认已授权")
        config = DeleteConfig(
            dry_run=body.dry_run,
            authorized=body.confirm_authorized,
            prefix_whitelist=PREFIX,
            limit=body.limit,
        )
        result = run_delete(body.keys, config)

        response = {
            "dry_run": body.dry_run,
            "deleted": result.deleted,
            "skipped": result.skipped,
            "would_delete": result.would_delete,
            "rejected": result.rejected,
            "failed": result.failed,
        }

        # SYNC-BR-001/002/003：仅在有实际（或将要）删除且请求同步清单时联动。
        if body.sync_manifest:
            failed_keys = {f["key"] for f in result.failed}
            rejected_keys = {r["key"] for r in result.rejected}
            affected_keys = [k for k in body.keys if k not in failed_keys and k not in rejected_keys]
            if config.limit:
                affected_keys = affected_keys[: config.limit]
            has_effect = result.deleted > 0 if not body.dry_run else result.would_delete > 0
            if has_effect and affected_keys:
                response["manifest_sync"] = run_manifest_sync(
                    affected_keys,
                    authorized=body.confirm_authorized,
                    dry_run=body.dry_run,
                )
        return response
