"""成品发布与回滚（EDIT1-BR-007）。

协议（publication.md）：
1. 预演：校验成品已人工 APPROVED、作品的该图片位置原图身份 == 成品 sourceSha、
   生成替换后的清单并给出 `expected_manifest_sha`（清单 digest）。
2. 真实发布：`check_write` + `confirm_authorized` + `expected_manifest_sha`，
   持生产锁 + 清单文件锁；读权威源/远端清单/删除标记，发现差异或已删除源即拒绝；
   上传成品对象并 HEAD 校验 → 保存旧清单备份 → 写 journal（PREPARED→UPLOADED）→
   写远端清单 → 原子替换本地权威源 → journal PUBLISHED。
   远端成功而本地失败 → `RECONCILIATION_REQUIRED`，阻止该作品后续发布直至人工核对。
3. 回滚：同一协议把旧 URL 写回远端与本地权威源，不删除成品对象。
4. 外部写者尚未统一、COS 无 CAS：真实写入额外要求环境闸门
   `NAIL_MEDIA_PUBLICATION_ENABLE_REAL=1`，否则一律阻断。

测试通过构造函数注入 client / 删除标记 / 远端清单读取器，不依赖真实网络与凭证。
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from nail_media.common.production_lock import production_lock
from nail_media.repository.asset_derivatives import AssetDerivatives
from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    utc_now,
)
from nail_media.repository.editing_publications import EditingPublications
from nail_media.service.cloud.works_manifest import (
    DEFAULT_KEY,
    apply_image_source,
    build_works_payload,
    load_source_works,
    publish_works,
    sha_from_image_url,
    source_sha_from_image_url,
    validate_works,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCE = REPO_ROOT / "config" / "works-source.json"
MANIFEST_LOCK_NAME = "works-manifest.lock"
MANIFEST_KEY = DEFAULT_KEY
REAL_PUBLISH_ENV = "NAIL_MEDIA_PUBLICATION_ENABLE_REAL"
PENDING_BLOCKING = ("PREPARED", "UPLOADED")
EXT_BY_MIME = {".webp": "image/webp", ".png": "image/png",
               ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def derivative_object_key(source_sha: str, output_sha: str, *, ext: str = ".webp") -> str:
    if len(source_sha) != 64 or len(output_sha) != 64:
        raise EditingInvalid("source_sha/output_sha 必须是 64 位 hex")
    suffix = ext if ext in EXT_BY_MIME else ".webp"
    return f"nails/derivatives/{source_sha.lower()}/{output_sha.lower()}{suffix}"


def base_url_of(old_url: str) -> str:
    marker = (old_url or "").find("/nails/")
    if marker <= 0:
        raise EditingInvalid("旧图 URL 不含 /nails/ 路径，无法推导成品地址")
    return old_url[:marker]


def new_url_for(old_url: str, key: str) -> str:
    return f"{base_url_of(old_url)}/{key}"


def manifest_digest(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _default_marks(base: str) -> list[dict]:
    try:
        with urllib.request.urlopen(f"{base}/meta/deleted_marks.json", timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001 - 404/空/网络异常按无标记处理（与 cloud.fetch_deleted_marks 一致）
        return []


def _default_remote_manifest(base: str) -> str:
    try:
        with urllib.request.urlopen(f"{base}/meta/works.json", timeout=15) as resp:
            return resp.read().decode("utf-8")
    except Exception as exc:  # noqa: BLE001
        raise EditingConflict(f"无法读取远端清单，拒绝真实发布：{exc}") from exc


def _default_client_factory():
    from nail_media.tool.cloud.cos_uploader import load_credentials_from_env, make_cos_client
    return make_cos_client(load_credentials_from_env())


def default_source_path(root) -> Path:
    """优先使用素材库根目录下的 works-source.json（隔离/测试），否则用仓库权威源。"""
    candidate = Path(root) / "works-source.json"
    return candidate if candidate.is_file() else DEFAULT_SOURCE


class PublicationService:
    def __init__(self, root, *, source_path=None, client_factory=None,
                 deleted_marks=None, remote_manifest=None, lock_dir=None):
        self.root = Path(root)
        self.db_path = self.root / "catalog.sqlite3"
        self.source_path = Path(source_path) if source_path is not None else default_source_path(self.root)
        self.lock_dir = Path(lock_dir) if lock_dir is not None else self.root
        self._client_factory = client_factory or _default_client_factory
        self._deleted_marks = deleted_marks or _default_marks
        self._remote_manifest = remote_manifest or _default_remote_manifest
        self.derivatives = AssetDerivatives(self.db_path)
        self.publications = EditingPublications(self.db_path)

    # ---------- 内部工具 ----------

    @contextmanager
    def _locks(self):
        self.lock_dir.mkdir(parents=True, exist_ok=True)
        lock_path = self.lock_dir / MANIFEST_LOCK_NAME
        try:
            with production_lock(self.root):
                with lock_path.open("a") as fh:
                    try:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError as exc:
                        raise EditingConflict("清单发布锁被占用，请稍后重试") from exc
                    try:
                        yield
                    finally:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except BlockingIOError as exc:
            raise EditingConflict("生产锁被占用，请稍后重试") from exc

    def _write_source_atomic(self, works: list[dict]) -> None:
        text = json.dumps(works, ensure_ascii=False, indent=2) + "\n"
        directory = self.source_path.parent
        fd, tmp = tempfile.mkstemp(prefix=".works-source-", suffix=".tmp", dir=str(directory))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.source_path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def _slot_source_sha(self, work: dict, slot: int) -> str:
        sources = work.get("imageSources")
        if isinstance(sources, list) and slot < len(sources) and isinstance(sources[slot], dict):
            sha = str(sources[slot].get("sourceSha", "")).lower()
            if sha:
                return sha
        return source_sha_from_image_url((work.get("images") or [""])[slot]) or ""

    def _load_state(self, derivative_id: str, work_id: str, slot: int) -> dict:
        derivative = self.derivatives.get(derivative_id)
        if derivative["review_status"] != "APPROVED":
            raise EditingConflict("成品未经人工批准（APPROVED）不能发布")
        works = load_source_works(str(self.source_path))
        index = next((i for i, w in enumerate(works) if str(w.get("id")) == work_id), None)
        if index is None:
            raise EditingNotFound("权威源中不存在该作品")
        work = works[index]
        images = work.get("images") or []
        if not isinstance(slot, int) or slot < 0 or slot >= len(images):
            raise EditingInvalid("slot 超出作品图片范围")
        slot_source = self._slot_source_sha(work, slot)
        source_sha = str(derivative["source_sha"]).lower()
        if slot_source != source_sha:
            raise EditingConflict("该图片位置的原图身份与成品 sourceSha 不一致，禁止按成品 SHA 重建作品")
        old_url = images[slot]
        local_path = derivative["local_path"]
        local_abs = self.root / local_path
        if not local_abs.is_file():
            raise EditingConflict("成品本地文件缺失，无法发布")
        if _file_sha256(local_abs) != str(derivative["output_sha"]).lower():
            raise EditingConflict("成品本地文件内容与登记的 output_sha 不一致")
        ext = Path(local_path).suffix.lower()
        key = derivative_object_key(source_sha, derivative["output_sha"], ext=ext)
        new_url = new_url_for(old_url, key)
        if old_url == new_url:
            raise EditingConflict("该成品已发布到该图片位置，不能重复发布")
        updated = apply_image_source(
            work, slot, source_sha=source_sha, derivative_id=derivative_id,
            output_sha=str(derivative["output_sha"]).lower(), new_url=new_url)
        new_works = list(works)
        new_works[index] = updated
        problems = validate_works(new_works)
        if problems:
            raise EditingInvalid("发布后清单校验失败：" + "；".join(problems[:5]))
        old_payload = build_works_payload(works)
        payload = build_works_payload(new_works)
        return {
            "derivative": derivative, "works": works, "index": index, "work": work,
            "updated": updated, "new_works": new_works, "old_payload": old_payload,
            "payload": payload, "old_digest": manifest_digest(old_payload),
            "digest": manifest_digest(payload), "old_url": old_url, "new_url": new_url,
            "object_key": key, "local_path": local_path, "ext": ext,
            "slot": slot, "work_id": work_id,
        }

    @staticmethod
    def _preview_view(state: dict, **extra) -> dict:
        return {
            "work_id": state["work_id"], "slot": state["slot"],
            "derivative_id": state["derivative"]["id"],
            "source_sha": state["derivative"]["source_sha"],
            "output_sha": state["derivative"]["output_sha"],
            "old_url": state["old_url"], "new_url": state["new_url"],
            "object_key": state["object_key"],
            "manifest_key": MANIFEST_KEY,
            "expected_manifest_sha": state["digest"],
            "derivative_type": state["derivative"]["derivative_type"],
            "dry_run": True, **extra,
        }

    def _base_for(self, state: dict) -> str:
        return base_url_of(state["old_url"])

    @staticmethod
    def _require_real_allowed(confirm_authorized: bool, expected_manifest_sha: str | None) -> None:
        if not confirm_authorized:
            raise PermissionError("真实发布需显式确认已授权（confirm_authorized=True）")
        if not expected_manifest_sha:
            raise EditingInvalid("真实发布必须提供预演返回的 expected_manifest_sha")
        if os.environ.get(REAL_PUBLISH_ENV) != "1":
            raise PermissionError(
                "外部写者尚未统一走发布锁，COS 也不支持 CAS，真实发布已阻断；"
                f"人工确认后设置 {REAL_PUBLISH_ENV}=1 才可执行")

    def _reject_blocked_state(self, state: dict, marks: list[dict] | None) -> None:
        work_id = state["work_id"]
        for pub in self.publications.by_work(work_id):
            if pub["status"] == "RECONCILIATION_REQUIRED":
                raise EditingConflict(
                    f"该作品存在待人工核对的发布记录 {pub['id']}（RECONCILIATION_REQUIRED），"
                    "核对/回滚前禁止继续发布")
            if pub["status"] in PENDING_BLOCKING:
                raise EditingConflict(f"该作品有进行中的发布记录 {pub['id']}（{pub['status']}）")
        if marks is not None:
            deleted = {str((m or {}).get("sha", "")).lower() for m in marks or []}
            if str(state["derivative"]["source_sha"]).lower() in deleted:
                raise EditingConflict("原图已被标记删除，禁止重新发布")

    # ---------- 对外接口 ----------

    def preview(self, derivative_id: str, work_id: str, slot: int) -> dict:
        state = self._load_state(derivative_id, work_id, slot)
        return self._preview_view(state)

    def publish(self, derivative_id: str, work_id: str, slot: int, *,
                dry_run: bool = True, confirm_authorized: bool = False,
                expected_manifest_sha: str | None = None) -> dict:
        state = self._load_state(derivative_id, work_id, slot)
        if expected_manifest_sha is not None and expected_manifest_sha != state["digest"]:
            raise EditingConflict("expected_manifest_sha 与当前清单不一致，请重新预演")
        if dry_run:
            return self._preview_view(state)
        self._require_real_allowed(confirm_authorized, expected_manifest_sha)

        with self._locks():
            state = self._load_state(derivative_id, work_id, slot)
            if expected_manifest_sha != state["digest"]:
                raise EditingConflict("清单在预演后已变化（expected_manifest_sha 不匹配）")
            base = self._base_for(state)
            marks = self._deleted_marks(base)
            self._reject_blocked_state(state, marks)
            remote_text = self._remote_manifest(base)
            if remote_text != state["old_payload"]:
                raise EditingConflict("远端清单与本地权威源不一致，拒绝发布")

            stamp = utc_now().replace(":", "").replace("-", "").replace("+", "")
            backup_rel = f"backups/works-manifest-{stamp}.json"
            backup_abs = self.root / backup_rel
            backup_abs.parent.mkdir(parents=True, exist_ok=True)
            backup_abs.write_text(state["old_payload"], encoding="utf-8")

            pub = self.publications.create(
                derivative_id, work_id, slot, old_url=state["old_url"],
                new_url=state["new_url"], object_key=state["object_key"],
                expected_manifest_sha=expected_manifest_sha, backup_path=backup_rel)
            client = self._client_factory()
            try:
                local_abs = self.root / state["local_path"]
                headers = {"Content-Type": EXT_BY_MIME.get(state["ext"], "image/webp")}
                client.put_object(state["object_key"], str(local_abs), headers)
                if not client.object_exists(state["object_key"]):
                    raise RuntimeError("上传后 HEAD 校验未找到对象")
            except Exception as exc:  # noqa: BLE001 - 上传失败统一落 FAILED
                self.publications.update_status(pub["id"], "FAILED", error_code="UPLOAD_FAILED")
                raise EditingConflict(f"成品上传失败：{exc}") from exc
            self.publications.update_status(pub["id"], "UPLOADED")

            try:
                publish_works(client, state["payload"], MANIFEST_KEY,
                              authorized=True, dry_run=False)
            except Exception as exc:  # noqa: BLE001
                self.publications.update_status(
                    pub["id"], "FAILED", error_code="MANIFEST_WRITE_FAILED")
                raise EditingConflict(f"远端清单写入失败：{exc}") from exc

            try:
                self._write_source_atomic(state["new_works"])
            except Exception as exc:  # noqa: BLE001
                self.publications.update_status(
                    pub["id"], "RECONCILIATION_REQUIRED", error_code="LOCAL_WRITE_FAILED")
                raise EditingConflict(
                    "远端清单已更新但本地权威源写入失败，已标记 RECONCILIATION_REQUIRED，"
                    f"需人工核对（发布记录 {pub['id']}）") from exc

            self.publications.update_status(pub["id"], "PUBLISHED")
            return self._preview_view(state, dry_run=False, status="PUBLISHED",
                                      publication_id=pub["id"], backup_path=backup_rel)

    def _rollback_state(self, pub: dict) -> dict:
        works = load_source_works(str(self.source_path))
        index = next((i for i, w in enumerate(works) if str(w.get("id")) == pub["work_id"]), None)
        if index is None:
            raise EditingNotFound("权威源中不存在该作品")
        work = works[index]
        slot = int(pub["slot"])
        images = list(work.get("images") or [])
        if not 0 <= slot < len(images):
            raise EditingInvalid("slot 超出作品图片范围")
        current_url = images[slot]
        if current_url == pub["old_url"]:
            # 本地权威源未落地（RECONCILIATION_REQUIRED），远端需回到当前权威源
            pass
        elif current_url != pub["new_url"]:
            raise EditingConflict("当前清单该位置已不是本次发布的成品，不能自动回滚")
        reverted = dict(work)
        new_images = list(images)
        new_images[slot] = pub["old_url"]
        reverted["images"] = new_images
        sources = work.get("imageSources")
        if isinstance(sources, list) and len(sources) == len(images):
            entries = [dict(e) if isinstance(e, dict) else {} for e in sources]
            if 0 <= slot < len(entries):
                entries[slot] = {
                    "sourceSha": source_sha_from_image_url(pub["old_url"]) or "",
                    "derivativeId": None,
                    "outputSha": sha_from_image_url(pub["old_url"]) or "",
                }
            if all(not e.get("derivativeId") for e in entries):
                reverted.pop("imageSources", None)
            else:
                reverted["imageSources"] = entries
        new_works = list(works)
        new_works[index] = reverted
        problems = validate_works(new_works)
        if problems:
            raise EditingInvalid("回滚后清单校验失败：" + "；".join(problems[:5]))
        old_payload = build_works_payload(works)
        payload = build_works_payload(new_works)
        return {
            "work_id": pub["work_id"], "slot": slot, "index": index,
            "old_payload": old_payload, "payload": payload,
            "new_works": new_works,
            "expected_manifest_sha": manifest_digest(payload),
        }

    def rollback(self, publication_id: str, *, dry_run: bool = True,
                 confirm_authorized: bool = False,
                 expected_manifest_sha: str | None = None) -> dict:
        pub = self.publications.get(publication_id)
        if pub["status"] not in ("PUBLISHED", "RECONCILIATION_REQUIRED"):
            raise EditingConflict(f"发布状态 {pub['status']} 不能回滚")
        state = self._rollback_state(pub)
        view = {
            "publication_id": publication_id, "work_id": pub["work_id"],
            "slot": pub["slot"], "old_url": pub["old_url"], "new_url": pub["new_url"],
            "object_key": pub["object_key"],
            "expected_manifest_sha": state["expected_manifest_sha"],
            "derivative_deleted": False, "dry_run": dry_run,
        }
        if dry_run:
            return view
        self._require_real_allowed(confirm_authorized, expected_manifest_sha)
        if expected_manifest_sha != state["expected_manifest_sha"]:
            raise EditingConflict("expected_manifest_sha 与回滚后的清单不一致，请重新预演")
        with self._locks():
            pub = self.publications.get(publication_id)
            if pub["status"] not in ("PUBLISHED", "RECONCILIATION_REQUIRED"):
                raise EditingConflict(f"发布状态 {pub['status']} 不能回滚")
            state = self._rollback_state(pub)
            if expected_manifest_sha != state["expected_manifest_sha"]:
                raise EditingConflict("清单在预演后已变化（expected_manifest_sha 不匹配）")
            base = base_url_of(pub["old_url"])
            remote_text = self._remote_manifest(base)
            if remote_text != state["old_payload"] and manifest_digest(remote_text) != manifest_digest(state["old_payload"]):
                # 远端可能停在"已写新清单、本地未写"的不一致态：按回滚后清单覆盖前先核对
                if pub["status"] != "RECONCILIATION_REQUIRED":
                    raise EditingConflict("远端清单与本地权威源不一致，拒绝回滚")
            client = self._client_factory()
            try:
                publish_works(client, state["payload"], MANIFEST_KEY,
                              authorized=True, dry_run=False)
            except Exception as exc:  # noqa: BLE001
                raise EditingConflict(f"远端清单回滚写入失败：{exc}") from exc
            try:
                self._write_source_atomic(state["new_works"])
            except Exception as exc:  # noqa: BLE001
                raise EditingConflict(
                    "远端已回滚但本地权威源写入失败，发布记录保持待核对状态") from exc
            self.publications.update_status(publication_id, "ROLLED_BACK")
            return {**view, "dry_run": False, "status": "ROLLED_BACK"}

    def resolve_reconciliation(self, publication_id: str, final_status: str) -> dict:
        """人工核对后把 RECONCILIATION_REQUIRED 落定为 PUBLISHED 或 ROLLED_BACK。"""
        if final_status not in ("PUBLISHED", "ROLLED_BACK"):
            raise EditingInvalid("核对结果只能是 PUBLISHED 或 ROLLED_BACK")
        pub = self.publications.get(publication_id)
        if pub["status"] != "RECONCILIATION_REQUIRED":
            raise EditingConflict(f"发布记录状态为 {pub['status']}，无需人工核对")
        return self.publications.update_status(publication_id, final_status)


def default_service(root) -> PublicationService:
    """路由默认构造；测试 monkeypatch 此函数注入 fake client / 临时权威源。"""
    return PublicationService(root)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - 运维 CLI
    import argparse

    parser = argparse.ArgumentParser(description="发布记录人工核对")
    parser.add_argument("--root", required=True)
    parser.add_argument("--resolve", nargs=2, metavar=("PUBLICATION_ID", "STATUS"),
                        help="把待核对记录落定为 PUBLISHED 或 ROLLED_BACK")
    args = parser.parse_args(argv)
    service = PublicationService(args.root)
    if args.resolve:
        result = service.resolve_reconciliation(*args.resolve)
        print(json.dumps({"id": result["id"], "status": result["status"]}, ensure_ascii=False))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
