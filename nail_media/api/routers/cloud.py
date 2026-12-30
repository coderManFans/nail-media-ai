"""云端上传路由：只读状态 + 受控上传（写保护 + 显式授权 + limit）。

复用 CHG-001 的 export_manifest / cos_uploader；凭证只从环境变量读取，
状态接口绝不回传密钥值（CLOUD-BR-001/002/003）。
"""
import json
import os
import sqlite3
import tempfile
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from nail_media.repository.asset_deletion_marks import mark_deleted, sync_cloud_marks
from nail_media.service.cloud import cloud_inventory
from nail_media.service.cloud.export_manifest import load_manifest_rows
from nail_media.service.cloud.works_manifest import (
    DERIVATIVE_PREFIX,
    append_deleted_marks,
    build_works_payload,
    consume_deleted_marks,
    derivative_keys_of_works,
    load_source_works,
    publish_works,
    remove_works_by_sha,
    sha_from_image_url,
    shas_from_deleted_marks,
    source_shas_of_work,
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
    # ASSETCLOUD-BR-001：指定 sha 列表时只上传这些素材（单条/批量）；
    # 不传则走全量 + limit 的既有行为（向后兼容）。
    shas: list[str] = Field(default_factory=list, max_length=500)


class AssetDeleteInput(BaseModel):
    shas: list[str] = Field(default_factory=list, max_length=500)
    dry_run: bool = True
    confirm_authorized: bool = False
    # 默认同时删云端对象；关闭时只做端上下架（删清单+打标）
    delete_objects: bool = True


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


class InventoryCleanupInput(BaseModel):
    """CLOUDINV-BR-004：云端对账清理输入；shas 为空表示全部不合格候选。"""
    shas: list[str] = Field(default_factory=list, max_length=5000)
    dry_run: bool = True
    confirm_authorized: bool = False
    limit: int = Field(default=0, ge=0, le=5000)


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


def _load_source_works_safe() -> list[dict]:
    try:
        return load_source_works(str(_source_path()))
    except (OSError, ValueError, TypeError):
        return []


def _inventory_manifest_sync(keys: list[str], *, authorized: bool, dry_run: bool) -> dict:
    """CLOUDINV-BR-004：清理后仅当命中作品清单时剔除并重发 works.json。"""
    if not keys:
        works = _load_source_works_safe()
        if dry_run:
            return {"dry_run": True, "would_remove_works": 0,
                    "remaining_works": len(works)}
        return {"dry_run": False, "removed_works": 0,
                "remaining_works": len(works), "written": False}
    if dry_run:
        return run_manifest_sync(keys, authorized=False, dry_run=True)
    source_works = _load_source_works_safe()
    target_shas = {s for k in keys if (s := sha_from_image_url(k)) is not None}
    if not any(source_shas_of_work(work) & target_shas for work in source_works):
        return {"dry_run": False, "removed_works": 0,
                "remaining_works": len(source_works), "written": False}
    return run_manifest_sync(keys, authorized=authorized, dry_run=False)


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
            if key.startswith(DERIVATIVE_PREFIX):
                continue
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


def _cloud_keys_for_shas(works: list[dict], shas: set[str]) -> list[str]:
    """从权威源作品的 images URL 提取这些 sha 对应的云端 key（nails/ 前缀）。"""
    keys: list[str] = []
    for w in works or []:
        item_shas = {
            s for url in (w.get("images") or [])
            if (s := sha_from_image_url(url)) is not None
        }
        if not (item_shas & shas):
            continue
        for url in (w.get("images") or []):
            sha = sha_from_image_url(url)
            if sha in shas:
                # 从 URL 路径取 nails/ 起始的 key
                marker = "/nails/"
                idx = (url or "").find(marker)
                if idx >= 0:
                    key = url[idx + 1:].split("?")[0]
                    # 成品对象受保护：不随原图删除/永久删除一起删（EDIT1-BR-007）
                    if key.startswith(DERIVATIVE_PREFIX):
                        continue
                    if key.startswith(PREFIX) and key not in keys:
                        keys.append(key)
    return keys


def run_delete_assets(
    shas: list[str], *, authorized: bool, dry_run: bool, delete_objects: bool = True,
) -> dict:
    """ASSETCLOUD-BR-002：从工作台按 sha 删除素材，覆盖云端 + 小程序端。

    1) 从权威源剔除作品、重发 meta/works.json（小程序下次启动即下架）。
    2) 追加 meta/deleted_marks.json（小程序本地按 sha 过滤，防止旧清单复活）。
    3) 删除 nails/ 云端对象（可关闭，仅做端上下架）。
    dry-run 只预览不写；真实执行必须 authorized。测试用 monkeypatch 替换本函数。
    """
    if not dry_run and not authorized:
        raise PermissionError("真实删除需显式授权（authorized=True）")
    targets = sorted({str(s).lower() for s in shas if s})
    if not targets:
        raise ValueError("未提供要删除的 sha")

    source_path = _source_path()
    source_works = load_source_works(str(source_path))
    kept, removed = remove_works_by_sha(source_works, targets)
    target_set = set(targets)
    candidate_keys = _cloud_keys_for_shas(source_works, target_set)
    if dry_run:
        return {
            "dry_run": True, "would_delete_cloud": len(candidate_keys) if delete_objects else 0,
            "would_remove_works": removed, "would_mark": len(targets), "written": False,
        }

    # 真实：写回权威源并重发 works.json
    source_path.write_text(json.dumps(kept, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    client = _build_client()
    pub = publish_works(client, build_works_payload(kept), "meta/works.json",
                        authorized=authorized, dry_run=False)

    # 删除云端对象（只删远端仍存在的原图对象；成品前缀受保护）
    deleted_objects = 0
    existing: list[str] = []
    if delete_objects:
        remote = set(client.list_keys(PREFIX))
        existing = [k for k in candidate_keys if k in remote]
        # 槽位被成品替换后，作品 URL 里已没有原图 key：按远端文件名 sha 找原图对象
        for key in sorted(remote):
            if key.startswith(DERIVATIVE_PREFIX) or key in existing:
                continue
            if sha_from_image_url(key) in target_set:
                existing.append(key)
        if existing:
            dr = delete_keys(existing, client, DeleteConfig(
                dry_run=False, authorized=authorized,
                prefix_whitelist=PREFIX, limit=0,
            ))
            deleted_objects = dr.deleted

    # 每个原图 sha 记一个原图对象 key（优先远端实际匹配到的，其次 URL 推导的）
    key_by_sha: dict[str, str] = {}
    for key in list(existing) + list(candidate_keys):
        sha = sha_from_image_url(key)
        if sha and sha not in key_by_sha:
            key_by_sha[sha] = key

    # 追加删除标记（小程序端按 sha 过滤防复活）
    marks = fetch_deleted_marks()
    entries = [{
        "sha": sha,
        "key": key_by_sha.get(sha, ""),
        "deletedAt": int(__import__("time").time() * 1000),
        "operator": "workbench",
    } for sha in targets]
    updated_marks, marked = append_deleted_marks(marks, entries)
    put_json(client, MARKS_KEY, updated_marks)

    return {
        "dry_run": False, "deleted_cloud": deleted_objects,
        "removed_works": removed, "remaining_works": len(kept),
        "marked": marked, **pub,
    }


def _protected_derivative_keys() -> set[str]:
    """权威源当前引用的成品对象 key（孤儿检测/删除都必须保护）。"""
    try:
        works = load_source_works(str(_source_path()))
    except (OSError, ValueError):
        return set()
    return derivative_keys_of_works(works)


def _editing_blockers(db_path: str, shas: list[str]) -> list[dict]:
    """EDIT1-BR-007：存在加工成品或发布记录的素材不许静默永久删除。"""
    import sqlite3

    targets = sorted({str(s).lower() for s in shas if s})
    if not targets or not Path(db_path).is_file():
        return []
    marks = ",".join("?" for _ in targets)
    blockers: list[dict] = []
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error:
        return []
    try:
        tables = {row["name"] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "asset_derivative" in tables:
            for row in conn.execute(
                    f"""SELECT source_sha, COUNT(*) AS n FROM asset_derivative
                        WHERE source_sha IN ({marks}) GROUP BY source_sha""", targets):
                blockers.append({"sha": row["source_sha"], "derivatives": row["n"],
                                 "publications": 0})
        if {"editing_publication", "asset_derivative"} <= tables:
            counts: dict[str, int] = {}
            for row in conn.execute(
                    f"""SELECT d.source_sha AS sha, COUNT(*) AS n
                        FROM editing_publication p
                        JOIN asset_derivative d ON d.id = p.derivative_id
                        WHERE d.source_sha IN ({marks}) GROUP BY d.source_sha""", targets):
                counts[row["sha"]] = row["n"]
            by_sha = {b["sha"]: b for b in blockers}
            for sha, n in counts.items():
                if sha in by_sha:
                    by_sha[sha]["publications"] = n
                else:
                    blockers.append({"sha": sha, "derivatives": 0, "publications": n})
    except sqlite3.Error:
        return blockers
    finally:
        conn.close()
    return blockers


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
            ctx.block_in_demo('云端上传')
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise HTTPException(403, "真实上传需显式确认已授权")
        db, image_dir = _paths(ctx)
        rows = load_manifest_rows(db, image_dir)
        # ASSETCLOUD-BR-001：指定 shas 时只上传这些素材（单条/批量），顺序按请求；
        # 不传时保持全量 + limit 的既有行为。未知 sha 静默忽略。
        if body.shas:
            by_sha = {str(r.get("sha256", "")).lower(): r for r in rows}
            rows = []
            seen: set[str] = set()
            for raw in body.shas:
                s = str(raw).lower()
                if s and s in by_sha and s not in seen:
                    rows.append(by_sha[s])
                    seen.add(s)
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
        protected = _protected_derivative_keys()
        orphans = set(diff_orphan_keys(remote, manifest_keys)) - protected
        objects = [
            {"key": k, "sha256": k.rsplit("/", 1)[-1].rsplit(".", 1)[0],
             "orphan": k in orphans, "protected": k in protected}
            for k in remote
        ]
        return {
            "configured": True,
            "objects": objects,
            "total": len(objects),
            "orphan_count": len(orphans),
        }

    @app.get("/api/cloud/inventory")
    def cloud_inventory_view():
        """CLOUDINV-BR-001/002/003：只读全量本地素材 vs 云端原图对账。"""
        db = str(ctx.root / "catalog.sqlite3")
        try:
            local = cloud_inventory.load_local_assets(db)
        except (OSError, ValueError, sqlite3.Error) as exc:
            raise HTTPException(503, "读取本地素材失败，请检查素材库后重试") from exc
        if not _credentials_configured():
            summary = cloud_inventory.build_inventory(
                local, [], prefix=PREFIX)['summary']
            return {
                "configured": False,
                "prefix": PREFIX,
                "summary": summary,
                "items": [],
                "hint": "尚未配置 COS 凭证，无法读取云端对象",
            }
        try:
            remote = list_remote_keys(PREFIX)
        except Exception as exc:  # noqa: BLE001 - 不向界面泄露底层异常与凭证
            raise HTTPException(502, "云端对象读取失败，请检查 COS 配置后重试") from exc
        works = _load_source_works_safe()
        marks = fetch_deleted_marks()
        inventory = cloud_inventory.build_inventory(
            local, remote, works=works, deleted_marks=marks, prefix=PREFIX,
        )
        return {
            "configured": True,
            "prefix": PREFIX,
            "summary": inventory["summary"],
            "items": inventory["items"],
            "hint": "",
        }

    @app.post("/api/cloud/inventory/cleanup")
    def cloud_inventory_cleanup(body: InventoryCleanupInput, request: Request):
        """CLOUDINV-BR-004：只删服务端重算的云端不合格原图，保留本地素材。"""
        if not body.dry_run:
            ctx.block_in_demo('云端清理')
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise HTTPException(403, "云端清理需显式确认已授权")
        if not _credentials_configured():
            raise HTTPException(400, "尚未配置 COS 凭证，无法执行云端清理")
        db = str(ctx.root / "catalog.sqlite3")
        try:
            local = cloud_inventory.load_local_assets(db)
        except (OSError, ValueError, sqlite3.Error) as exc:
            raise HTTPException(503, "读取本地素材失败，请检查素材库后重试") from exc
        try:
            remote = list_remote_keys(PREFIX)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, "云端对象读取失败，请检查 COS 配置后重试") from exc
        works = _load_source_works_safe()
        marks = fetch_deleted_marks()
        inventory = cloud_inventory.build_inventory(
            local, remote, works=works, deleted_marks=marks, prefix=PREFIX,
        )
        selected, target_rejected = cloud_inventory.select_cleanup_targets(
            inventory["items"], body.shas,
        )
        all_keys = [key for entry in selected for key in entry["keys"]]
        attempt_keys = all_keys[: body.limit] if body.limit else list(all_keys)
        limited_out = len(all_keys) - len(attempt_keys)
        config = DeleteConfig(
            dry_run=body.dry_run,
            authorized=body.confirm_authorized,
            prefix_whitelist=PREFIX,
            limit=0,
        )
        result = DeleteResult()
        if attempt_keys:
            try:
                result = delete_keys(attempt_keys, _build_client(), config)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
        result.skipped += limited_out

        failed_keys = {item.get("key") for item in result.failed}
        succeeded_entries = [
            entry for entry in selected
            if entry["keys"] and all(
                key in attempt_keys and key not in failed_keys
                for key in entry["keys"]
            )
        ]
        succeeded_keys = [key for entry in succeeded_entries for key in entry["keys"]]
        manifest_sync = _inventory_manifest_sync(
            succeeded_keys, authorized=body.confirm_authorized, dry_run=body.dry_run,
        )
        return {
            "dry_run": body.dry_run,
            "selected": len(selected),
            "selected_keys": len(all_keys),
            "would_delete": result.would_delete,
            "deleted": result.deleted,
            "skipped": result.skipped,
            "rejected": list(result.rejected) + target_rejected,
            "failed": result.failed,
            "manifest_sync": manifest_sync,
        }

    @app.post("/api/cloud/delete")
    def cloud_delete(body: CloudDeleteInput, request: Request):
        # 真实删除必须过写保护 + 显式授权；dry-run 是只读探测，不要求写权限。
        if not body.dry_run:
            ctx.block_in_demo('云端删除')
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise HTTPException(403, "真实删除需显式确认已授权")
        protected_keys = [k for k in body.keys if str(k).startswith(DERIVATIVE_PREFIX)]
        allowed_keys = [k for k in body.keys if not str(k).startswith(DERIVATIVE_PREFIX)]
        config = DeleteConfig(
            dry_run=body.dry_run,
            authorized=body.confirm_authorized,
            prefix_whitelist=PREFIX,
            limit=body.limit,
        )
        result = run_delete(allowed_keys, config)

        response = {
            "dry_run": body.dry_run,
            "deleted": result.deleted,
            "skipped": result.skipped,
            "would_delete": result.would_delete,
            "rejected": list(result.rejected) + [
                {"key": k, "reason": "成品对象受保护，不能直接删除"} for k in protected_keys],
            "failed": result.failed,
        }

        # SYNC-BR-001/002/003：仅在有实际（或将要）删除且请求同步清单时联动。
        if body.sync_manifest:
            failed_keys = {f["key"] for f in result.failed}
            rejected_keys = {r["key"] for r in result.rejected}
            affected_keys = [k for k in allowed_keys
                             if k not in failed_keys and k not in rejected_keys]
            if config.limit:
                affected_keys = affected_keys[: config.limit]
            has_effect = result.deleted > 0 if not body.dry_run else result.would_delete > 0
            if has_effect and affected_keys:
                response["manifest_sync"] = run_manifest_sync(
                    affected_keys,
                    authorized=body.confirm_authorized,
                    dry_run=body.dry_run,
                )
                if not body.dry_run:
                    affected_shas = [s for k in affected_keys if (s := sha_from_image_url(k))]
                    response["marked_local"] = mark_deleted(
                        str(ctx.root / "catalog.sqlite3"), affected_shas
                    )
        return response

    @app.get("/api/cloud/deleted-marks")
    def cloud_deleted_marks():
        """PERMDEL-BR-002：拉取云端删除标记，标出权威源中待永久删除的作品。"""
        marks = fetch_deleted_marks()
        shas = shas_from_deleted_marks(marks)
        # 回填云端历史删除标记到本地素材库，保证旧记录也能显示「已删除」
        synced_local = sync_cloud_marks(str(ctx.root / "catalog.sqlite3"), marks)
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
            "synced_local": synced_local,
            "deleted_shas": shas,
            "pending_count": len(pending),
            "pending": pending_rows,
            "hint": "" if shas else "云端暂无删除标记；小程序后台删除作品后会出现在这里",
        }

    @app.post("/api/cloud/permanent-delete")
    def cloud_permanent_delete(body: PermanentDeleteInput, request: Request):
        """PERMDEL-BR-003：工作台永久删除（需写保护 + 显式授权）。"""
        if not body.dry_run:
            ctx.block_in_demo('云端永久删除')
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise HTTPException(403, "真实永久删除需显式确认已授权")
        if not body.shas:
            raise HTTPException(400, "未提供要永久删除的 sha")
        db, _image_dir = _paths(ctx)
        blockers = _editing_blockers(db, body.shas)
        if blockers and not body.dry_run:
            raise HTTPException(409, {
                "code": "DERIVATIVE_EXISTS",
                "message": "该素材存在加工成品或发布记录，请先在加工工作台人工处理（第一期不静默级联）",
                "retryable": False,
                "blockers": blockers,
            })
        try:
            result = run_permanent_delete(
                body.shas,
                authorized=body.confirm_authorized,
                dry_run=body.dry_run,
                delete_objects=body.delete_objects,
            )
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if not body.dry_run:
            result["marked_local"] = mark_deleted(str(ctx.root / "catalog.sqlite3"), body.shas)
        if blockers:
            result = {**result, "blockers": blockers}
        return result

    @app.post("/api/cloud/delete-assets")
    def cloud_delete_assets(body: AssetDeleteInput, request: Request):
        """ASSETCLOUD-BR-002：按 sha 删除素材，覆盖云端 + 小程序端（两侧同步下架）。"""
        if not body.dry_run:
            ctx.block_in_demo('云端删除')
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise HTTPException(403, "真实删除需显式确认已授权")
        if not body.shas:
            raise HTTPException(400, "未提供要删除的 sha")
        try:
            result = run_delete_assets(
                body.shas,
                authorized=body.confirm_authorized,
                dry_run=body.dry_run,
                delete_objects=body.delete_objects,
            )
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if not body.dry_run:
            # 本地素材管理同步标记「已删除」，避免已删图片仍在列表里
            targets = [str(s).lower() for s in body.shas if s]
            result["marked_local"] = mark_deleted(str(ctx.root / "catalog.sqlite3"), targets)
        return result
