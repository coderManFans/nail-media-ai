"""云端上传路由：只读状态 + 受控上传（写保护 + 显式授权 + limit）。

复用 CHG-001 的 export_manifest / cos_uploader；凭证只从环境变量读取，
状态接口绝不回传密钥值（CLOUD-BR-001/002/003）。
"""
import json
import os
import tempfile
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from nail_media.service.cloud.export_manifest import load_manifest_rows
from nail_media.service.cloud.works_manifest import (
    build_works_payload,
    consume_deleted_marks,
    load_source_works,
    publish_works,
    remove_works_by_sha,
    sha_from_image_url,
    shas_from_deleted_marks,
    works_pending_permanent_delete,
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


class PermanentDeleteInput(BaseModel):
    shas: list[str] = Field(default_factory=list, max_length=500)
    dry_run: bool = True
    confirm_authorized: bool = False
    delete_objects: bool = True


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
MARKS_KEY = "meta/deleted_marks.json"
MARKS_URL = (
    "https://6368-chilly-sloth-d3g866iwx1c812c87-1569944447.cos.ap-shanghai.myqcloud.com/"
    + MARKS_KEY
)


def fetch_deleted_marks(url: str = MARKS_URL) -> list[dict]:
    """从公有读直链拉取云端删除标记；404/空/网络异常视为无标记。"""
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def put_json(client, key: str, obj) -> None:
    """把 JSON 对象覆盖写到云端 key（临时文件中转，不落盘凭证）。"""
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        client.put_object(key, tmp, {"Content-Type": "application/json"})
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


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


def run_permanent_delete(
    shas: list[str], *, authorized: bool, dry_run: bool, delete_objects: bool = True,
) -> dict:
    """PERMDEL-BR-003：工作台永久删除。

    1) 从权威源剔除命中 sha 的作品，重发 meta/works.json（小程序下次启动下架）。
    2) 按标记里的 key 删除云端残留图片（云函数已删过的会先对照远端清单，避免无效重试）。
    3) 从 meta/deleted_marks.json 消费这些 sha 的标记（已处理，不再显示为待永久删除）。
    dry-run 只预览不写；真实执行必须 authorized。测试用 monkeypatch 替换本函数。
    """
    if not dry_run and not authorized:
        raise PermissionError("真实永久删除需显式授权（authorized=True）")
    targets = sorted({str(s).lower() for s in shas if s})
    if not targets:
        raise ValueError("未提供要永久删除的 sha")

    source_path = _source_path()
    source_works = load_source_works(str(source_path))
    kept, removed = remove_works_by_sha(source_works, targets)
    if dry_run:
        return {
            "dry_run": True, "would_remove_works": removed,
            "remaining_works": len(kept), "written": False,
        }

    # 真实：写回权威源并重发 works.json
    source_path.write_text(json.dumps(kept, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    client = _build_client()
    pub = publish_works(client, build_works_payload(kept), "meta/works.json",
                        authorized=authorized, dry_run=False)

    # 删除云端残留对象（只删远端仍存在的，避免对已由云函数删掉的对象无效重试）
    deleted_objects = 0
    if delete_objects:
        marks = fetch_deleted_marks()
        candidate_keys = []
        for m in marks:
            sha = str((m or {}).get("sha", "")).lower()
            key = str((m or {}).get("key", ""))
            if sha in targets and key.startswith(PREFIX) and key not in candidate_keys:
                candidate_keys.append(key)
        if candidate_keys:
            remote = set(client.list_keys(PREFIX))
            existing = [k for k in candidate_keys if k in remote]
            if existing:
                dr = delete_keys(existing, client, DeleteConfig(
                    dry_run=False, authorized=authorized,
                    prefix_whitelist=PREFIX, limit=0,
                ))
                deleted_objects = dr.deleted

    # 消费标记：同 sha 的多条记录全部移除
    marks = fetch_deleted_marks()
    remaining_marks, consumed = consume_deleted_marks(marks, targets)
    put_json(client, MARKS_KEY, remaining_marks)

    return {
        "dry_run": False, "removed_works": removed, "remaining_works": len(kept),
        "consumed_marks": consumed, "deleted_objects": deleted_objects, **pub,
    }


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

    @app.get("/api/cloud/deleted-marks")
    def cloud_deleted_marks():
        """PERMDEL-BR-002：拉取云端删除标记，标出权威源中待永久删除的作品。"""
        marks = fetch_deleted_marks()
        shas = shas_from_deleted_marks(marks)
        source_works = load_source_works(str(_source_path()))
        pending = works_pending_permanent_delete(source_works, shas)
        pending_rows = []
        for w in pending:
            first = (w.get("images") or [""])[0]
            pending_rows.append({
                "sha": sha_from_image_url(first),
                "key": first,
                "work": w,
            })
        return {
            "configured": _credentials_configured(),
            "marks_count": len(marks),
            "deleted_shas": shas,
            "pending_count": len(pending),
            "pending": pending_rows,
            "hint": "" if shas else "云端暂无删除标记；小程序后台删除作品后会出现在这里",
        }

    @app.post("/api/cloud/permanent-delete")
    def cloud_permanent_delete(body: PermanentDeleteInput, request: Request):
        """PERMDEL-BR-003：工作台永久删除（需写保护 + 显式授权）。"""
        if not body.dry_run:
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise HTTPException(403, "真实永久删除需显式确认已授权")
        if not body.shas:
            raise HTTPException(400, "未提供要永久删除的 sha")
        try:
            return run_permanent_delete(
                body.shas,
                authorized=body.confirm_authorized,
                dry_run=body.dry_run,
                delete_objects=body.delete_objects,
            )
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
