"""EDIT1-BR-007 发布与删除兼容：清单身份、发布协议、回滚、锁、删除保护。

全部在 tmp_path 造临时素材库 + 临时权威源 + 内存 fake COS 客户端，不联网、不碰真实
config/works-source.json 与生产库。
"""
from __future__ import annotations

import fcntl
import hashlib
import io
import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nail_media.api.application import create_app
from nail_media.common.production_lock import production_lock
from nail_media.repository import editing_migration as migration
from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
)
from nail_media.repository.editing_publications import EditingPublications
from nail_media.service.cloud import works_manifest as wm
from nail_media.service.editing import executor
from nail_media.service.editing.editing_service import EditingService
from nail_media.service.editing.publication_service import (
    REAL_PUBLISH_ENV,
    PublicationService,
    base_url_of,
    derivative_object_key,
    manifest_digest,
)

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://6368-demo.cos.ap-shanghai.myqcloud.com"
ORIGIN = {"Origin": "http://localhost:5173"}
RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.5}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 512}},
    ],
}


# ---------------------------------------------------------------------------
# 夹具与假对象
# ---------------------------------------------------------------------------

def textured_bytes(size=(80, 80), seed=5) -> bytes:
    rng = np.random.default_rng(seed)
    width, height = size
    base = np.linspace(20, 210, width, dtype="float32")[None, :, None]
    noise = rng.normal(0, 8, size=(height, width, 1)).astype("float32")
    canvas = np.clip(np.repeat(base, height, axis=0) + noise, 0, 255).astype("uint8")
    buffer = io.BytesIO()
    Image.fromarray(np.repeat(canvas, 3, axis=2)).save(buffer, format="PNG")
    return buffer.getvalue()


def add_asset(root: Path, seed=5) -> str:
    data = textured_bytes(seed=seed)
    sha = hashlib.sha256(data).hexdigest()
    images = root / "images"
    images.mkdir(parents=True, exist_ok=True)
    path = images / f"{sha}.png"
    path.write_bytes(data)
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT OR REPLACE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({"path": str(path), "width": 80, "height": 80})))
    return sha


class FakeCos:
    """内存 COS：只实现发布/上传/删除用到的接口，记录调用顺序。"""

    def __init__(self, objects: dict[str, bytes] | None = None):
        self.objects: dict[str, bytes] = dict(objects or {})
        self.calls: list[str] = []
        self.fail_put_for: set[str] = set()
        self.fail_manifest = False
        self.head_lies = False

    def object_exists(self, key: str) -> bool:
        self.calls.append(f"head:{key}")
        if self.head_lies and key.startswith("nails/derivatives/"):
            return False
        return key in self.objects

    def put_object(self, key: str, local_path: str, headers: dict) -> dict:
        self.calls.append(f"put:{key}")
        if key in self.fail_put_for:
            raise RuntimeError("模拟上传失败")
        if key == "meta/works.json" and self.fail_manifest:
            raise RuntimeError("模拟清单写入失败")
        self.objects[key] = Path(local_path).read_bytes()
        return {"url": f"{BASE}/{key}"}

    def list_keys(self, prefix: str) -> list[str]:
        return sorted(k for k in self.objects if k.startswith(prefix))

    def delete_object(self, key: str) -> None:
        self.calls.append(f"delete:{key}")
        self.objects.pop(key, None)


def make_work(work_id: str, *shas: str) -> dict:
    return {"id": work_id, "title": f"作品 {work_id}",
            "images": [f"{BASE}/nails/{sha}.jpg" for sha in shas]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """临时素材库 + 已批准成品 + 临时权威源 + 内存 COS。"""
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    monkeypatch.setenv(REAL_PUBLISH_ENV, "1")
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    service = EditingService(root)
    recipe = service.create_recipe("基础", RECIPE)
    sha = add_asset(root)
    other_sha = add_asset(root, seed=9)
    task = service.create_task([sha], recipe["id"], "publish-1")
    assert executor.execute_run(root, task["runs"][0])["status"] == "SUCCEEDED"
    derivative = service.list_derivatives(sha)["items"][0]
    service.review_derivative(derivative["id"], "APPROVED")
    derivative = service.get_derivative(derivative["id"])

    works = [make_work("cloud_aaa", sha, other_sha),
             make_work("cloud_bbb", other_sha)]
    source_path = root / "works-source.json"
    source_path.write_text(json.dumps(works, ensure_ascii=False, indent=2), encoding="utf-8")
    cos = FakeCos({"meta/works.json": wm.build_works_payload(works).encode("utf-8")})
    marks: list[dict] = []
    service_pub = PublicationService(
        root, source_path=source_path, client_factory=lambda: cos,
        deleted_marks=lambda base: list(marks),
        remote_manifest=lambda base: cos.objects["meta/works.json"].decode("utf-8"))
    return {"root": root, "tmp_path": tmp_path, "service": service, "recipe": recipe,
            "sha": sha, "other_sha": other_sha, "derivative": derivative,
            "source_path": source_path, "cos": cos, "marks": marks,
            "pub": service_pub, "works": works}


# ---------------------------------------------------------------------------
# 1. 清单身份（works_manifest）
# ---------------------------------------------------------------------------

def test_source_sha_helpers_recognize_derivative_urls_and_legacy_urls():
    src = "a" * 64
    out = "b" * 64
    derivative_url = f"{BASE}/nails/derivatives/{src}/{out}.webp"
    assert wm.sha_from_image_url(derivative_url) == out
    assert wm.source_sha_from_image_url(derivative_url) == src
    legacy_url = f"{BASE}/nails/{src}.jpg"
    assert wm.source_sha_from_image_url(legacy_url) == src
    assert base_url_of(derivative_url) == BASE
    with pytest.raises(EditingInvalid):
        base_url_of("https://example.com/no-prefix.jpg")


def test_source_shas_prefers_image_sources_but_falls_back_to_url():
    src, out = "a" * 64, "b" * 64
    work = {"id": "cloud_1",
            "images": [f"{BASE}/nails/derivatives/{src}/{out}.webp", f"{BASE}/nails/{'c' * 64}.jpg"],
            "imageSources": [{"sourceSha": src, "derivativeId": "d1", "outputSha": out},
                             {"sourceSha": "c" * 64, "derivativeId": None, "outputSha": "c" * 64}]}
    assert wm.source_shas_of_work(work) == {src, "c" * 64}
    # 旧作品无 imageSources：从 URL 提取（成品 URL 取路径源段，而不是输出文件名）
    legacy = {"id": "cloud_2", "images": [f"{BASE}/nails/derivatives/{src}/{out}.webp"]}
    assert wm.source_shas_of_work(legacy) == {src}
    # 带成品 URL 且按原图 sha 删除：命中；按输出 sha 删除：不命中
    kept, removed = wm.remove_works_by_sha([legacy], [src])
    assert removed == 1 and kept == []
    kept, removed = wm.remove_works_by_sha([legacy], [out])
    assert removed == 0 and len(kept) == 1
    assert wm.works_pending_permanent_delete([legacy], [src]) == [legacy]


def test_apply_image_source_backfills_legacy_entries_and_rejects_wrong_slot():
    sha_a, sha_b, out = "a" * 64, "b" * 64, "c" * 64
    work = make_work("cloud_x", sha_a, sha_b)
    new_url = f"{BASE}/nails/derivatives/{sha_a}/{out}.webp"
    updated = wm.apply_image_source(work, 0, source_sha=sha_a, derivative_id="d1",
                                    output_sha=out, new_url=new_url)
    assert updated["images"][0] == new_url
    assert updated["images"][1] == work["images"][1]
    assert updated["imageSources"] == [
        {"sourceSha": sha_a, "derivativeId": "d1", "outputSha": out},
        {"sourceSha": sha_b, "derivativeId": None, "outputSha": sha_b},
    ]
    assert "imageSources" not in work                     # 不改原对象
    with pytest.raises(ValueError):
        wm.apply_image_source(work, 0, source_sha=sha_b, derivative_id="d1",
                              output_sha=out, new_url=new_url)
    with pytest.raises(ValueError):
        wm.apply_image_source(work, 5, source_sha=sha_a, derivative_id="d1",
                              output_sha=out, new_url=new_url)


def test_validate_works_catches_bad_identity_fields():
    src, out = "a" * 64, "b" * 64
    assert wm.validate_works([make_work("cloud_ok", src)]) == []
    # 成品 URL 却缺 imageSources → 拒绝（禁止按成品 SHA 认作品）
    bad_missing = {"id": "cloud_1", "images": [f"{BASE}/nails/derivatives/{src}/{out}.webp"]}
    assert any("缺少 imageSources" in p for p in wm.validate_works([bad_missing]))
    # 长度不一致 / 非法 hex / sourceSha 与 URL 不一致 / 成品条目缺 derivativeId
    base_work = {"id": "cloud_2", "images": [f"{BASE}/nails/{src}.jpg"],
                 "imageSources": [{"sourceSha": src, "derivativeId": None, "outputSha": src}]}
    assert wm.validate_works([base_work]) == []
    assert wm.validate_works([{**base_work, "imageSources": []}])
    assert wm.validate_works([{**base_work, "imageSources": [
        {"sourceSha": "nope", "derivativeId": None, "outputSha": src}]}])
    mismatch = {**base_work, "images": [f"{BASE}/nails/{'c' * 64}.jpg"]}
    assert any("不一致" in p for p in wm.validate_works([mismatch]))
    derivative_no_id = {
        "id": "cloud_3", "images": [f"{BASE}/nails/derivatives/{src}/{out}.webp"],
        "imageSources": [{"sourceSha": src, "derivativeId": None, "outputSha": out}]}
    assert any("derivativeId" in p for p in wm.validate_works([derivative_no_id]))


def test_derivative_keys_of_works_lists_referenced_objects():
    src, out = "a" * 64, "b" * 64
    works = [{"id": "cloud_1", "images": [
        f"{BASE}/nails/derivatives/{src}/{out}.webp?sign=1", f"{BASE}/nails/{src}.jpg"]}]
    assert wm.derivative_keys_of_works(works) == {f"nails/derivatives/{src}/{out}.webp"}
    assert wm.derivative_keys_of_works([make_work("cloud_2", src)]) == set()


# ---------------------------------------------------------------------------
# 2. 预演（预览）
# ---------------------------------------------------------------------------

def test_preview_returns_slot_urls_object_key_and_manifest_digest(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    assert preview["dry_run"] is True
    assert preview["work_id"] == "cloud_aaa" and preview["slot"] == 0
    assert preview["old_url"] == env["works"][0]["images"][0]
    expected_key = derivative_object_key(env["sha"], env["derivative"]["output_sha"])
    assert preview["object_key"] == expected_key
    assert preview["new_url"] == f"{BASE}/{expected_key}"
    assert preview["manifest_key"] == "meta/works.json"
    # digest 与实际替换后的清单一致
    updated = wm.apply_image_source(env["works"][0], 0, source_sha=env["sha"],
                                    derivative_id=env["derivative"]["id"],
                                    output_sha=env["derivative"]["output_sha"],
                                    new_url=preview["new_url"])
    new_works = [updated, env["works"][1]]
    assert preview["expected_manifest_sha"] == manifest_digest(wm.build_works_payload(new_works))
    with pytest.raises(EditingConflict):
        env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 1)


def test_preview_requires_approved_derivative(env):
    service = env["service"]
    service.review_derivative(env["derivative"]["id"], "REJECTED", reason="不好看")
    with pytest.raises(EditingConflict, match="APPROVED"):
        env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)


def test_preview_rejects_source_identity_mismatch(env):
    # slot 1 是另一张原图，不能拿这张成品替换；更不能用输出 sha 冒充原图
    with pytest.raises(EditingConflict, match="sourceSha"):
        env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 1)


def test_preview_unknown_work_slot_and_missing_file(env):
    with pytest.raises(EditingNotFound):
        env["pub"].preview(env["derivative"]["id"], "cloud_missing", 0)
    with pytest.raises(EditingInvalid):
        env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 2)
    local = env["root"] / env["derivative"]["local_path"]
    data = local.read_bytes()
    local.unlink()
    with pytest.raises(EditingConflict, match="缺失"):
        env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    local.write_bytes(b"tampered")
    with pytest.raises(EditingConflict, match="output_sha"):
        env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    local.write_bytes(data)


def test_preview_refuses_work_missing_source_in_misaligned_image_sources(env):
    works = json.loads(env["source_path"].read_text(encoding="utf-8"))
    works[0] = {"id": "cloud_aaa", "images": [f"{BASE}/nails/derivatives/{'f' * 64}/{'e' * 64}.webp"]}
    env["source_path"].write_text(json.dumps(works), encoding="utf-8")
    # 该位置身份是 f*64，不是本成品的原图
    with pytest.raises(EditingConflict):
        env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)


# ---------------------------------------------------------------------------
# 3. 真实发布协议
# ---------------------------------------------------------------------------

def test_publish_dry_run_does_not_touch_anything(env):
    result = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=True)
    assert result["dry_run"] is True and "publication_id" not in result
    assert env["cos"].calls == []
    assert env["pub"].publications.list()["total"] == 0
    before = json.loads(env["source_path"].read_text(encoding="utf-8"))
    assert before == env["works"]
    assert not (env["root"] / "backups").exists()


def test_publish_real_requires_authorization_digest_and_env_gate(env, monkeypatch):
    state = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    digest = state["expected_manifest_sha"]
    with pytest.raises(PermissionError, match="confirm_authorized"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=False, expected_manifest_sha=digest)
    with pytest.raises(EditingInvalid, match="expected_manifest_sha"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True, expected_manifest_sha=None)
    monkeypatch.delenv(REAL_PUBLISH_ENV, raising=False)
    with pytest.raises(PermissionError, match=REAL_PUBLISH_ENV):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True, expected_manifest_sha=digest)
    monkeypatch.setenv(REAL_PUBLISH_ENV, "0")
    with pytest.raises(PermissionError):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True, expected_manifest_sha=digest)
    assert env["cos"].calls == [] and env["pub"].publications.list()["total"] == 0


def test_publish_rejects_stale_expected_manifest_sha(env):
    with pytest.raises(EditingConflict, match="expected_manifest_sha"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True, expected_manifest_sha="0" * 64)
    with pytest.raises(EditingConflict, match="expected_manifest_sha"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=True,
                           expected_manifest_sha="0" * 64)
    assert env["pub"].publications.list()["total"] == 0


def test_publish_happy_path_uploads_manifest_and_updates_local_source(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    result = env["pub"].publish(
        env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
        confirm_authorized=True, expected_manifest_sha=preview["expected_manifest_sha"])
    assert result["status"] == "PUBLISHED" and result["dry_run"] is False
    assert result["publication_id"]

    # 对象上传 + HEAD 校验 + 清单写入（顺序：成品先于清单）
    calls = env["cos"].calls
    upload_idx = calls.index(f"put:{preview['object_key']}")
    manifest_idx = calls.index("put:meta/works.json")
    assert upload_idx < manifest_idx
    assert f"head:{preview['object_key']}" in calls[:manifest_idx]
    assert env["cos"].objects[preview["object_key"]].startswith(b"RIFF")

    # 本地权威源已原子替换：新 URL + imageSources（旧槽位补 sourceSha）
    works = json.loads(env["source_path"].read_text(encoding="utf-8"))
    updated = works[0]
    assert updated["images"][0] == preview["new_url"]
    assert updated["images"][1] == env["works"][0]["images"][1]     # 其它槽位不动
    assert updated["imageSources"][0] == {
        "sourceSha": env["sha"], "derivativeId": env["derivative"]["id"],
        "outputSha": env["derivative"]["output_sha"]}
    assert updated["imageSources"][1] == {
        "sourceSha": env["other_sha"], "derivativeId": None, "outputSha": env["other_sha"]}
    assert works[1] == env["works"][1]                              # 其它作品不动
    assert wm.validate_works(works) == []
    # 远端清单与本地权威源字节一致
    assert env["cos"].objects["meta/works.json"].decode("utf-8") == wm.build_works_payload(works)

    # journal：PUBLISHED + 旧清单备份
    pubs = env["pub"].publications.list()["items"]
    assert len(pubs) == 1 and pubs[0]["status"] == "PUBLISHED"
    backup = env["root"] / pubs[0]["backup_path"]
    assert backup.read_text(encoding="utf-8") == wm.build_works_payload(env["works"])
    assert pubs[0]["old_url"] == preview["old_url"]
    assert pubs[0]["new_url"] == preview["new_url"]


def test_publish_requires_remote_manifest_to_match_authority(env):
    env["cos"].objects["meta/works.json"] = wm.build_works_payload(
        [make_work("cloud_aaa", env["sha"], env["other_sha"]), make_work("cloud_zzz", env["sha"])]
    ).encode("utf-8")
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    with pytest.raises(EditingConflict, match="远端清单与本地权威源不一致"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True,
                           expected_manifest_sha=preview["expected_manifest_sha"])
    assert env["pub"].publications.list()["total"] == 0
    assert "put:meta/works.json" not in env["cos"].calls


def test_publish_refuses_deleted_source_in_marks(env):
    env["marks"].append({"sha": env["sha"], "key": f"nails/{env['sha']}.jpg"})
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    with pytest.raises(EditingConflict, match="删除"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True,
                           expected_manifest_sha=preview["expected_manifest_sha"])
    assert env["cos"].calls == []
    assert env["pub"].publications.list()["total"] == 0


def test_publish_upload_failure_marks_failed_and_writes_no_manifest(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    env["cos"].fail_put_for.add(preview["object_key"])
    with pytest.raises(EditingConflict, match="上传失败"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True,
                           expected_manifest_sha=preview["expected_manifest_sha"])
    pubs = env["pub"].publications.list()["items"]
    assert pubs[0]["status"] == "FAILED" and pubs[0]["error_code"] == "UPLOAD_FAILED"
    assert "put:meta/works.json" not in env["cos"].calls
    assert json.loads(env["source_path"].read_text(encoding="utf-8")) == env["works"]
    # 失败记录不阻塞重试
    env["cos"].fail_put_for.clear()
    retry = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                               confirm_authorized=True,
                               expected_manifest_sha=preview["expected_manifest_sha"])
    assert retry["status"] == "PUBLISHED"


def test_publish_head_mismatch_after_upload_marks_failed(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    env["cos"].head_lies = True
    with pytest.raises(EditingConflict, match="HEAD"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True,
                           expected_manifest_sha=preview["expected_manifest_sha"])
    pubs = env["pub"].publications.list()["items"]
    assert pubs[0]["status"] == "FAILED" and pubs[0]["error_code"] == "UPLOAD_FAILED"
    assert "put:meta/works.json" not in env["cos"].calls


def test_publish_manifest_write_failure_marks_failed_and_keeps_source(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    env["cos"].fail_manifest = True
    with pytest.raises(EditingConflict, match="远端清单写入失败"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True,
                           expected_manifest_sha=preview["expected_manifest_sha"])
    pubs = env["pub"].publications.list()["items"]
    assert pubs[0]["status"] == "FAILED" and pubs[0]["error_code"] == "MANIFEST_WRITE_FAILED"
    assert json.loads(env["source_path"].read_text(encoding="utf-8")) == env["works"]
    # 重试同样可从 FAILED 继续
    env["cos"].fail_manifest = False
    done = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                              confirm_authorized=True,
                              expected_manifest_sha=preview["expected_manifest_sha"])
    assert done["status"] == "PUBLISHED"


def test_remote_ok_local_write_failure_marks_reconciliation_and_blocks_next_publish(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    original = env["pub"]._write_source_atomic

    def boom(works):
        raise OSError("磁盘满")

    env["pub"]._write_source_atomic = boom
    with pytest.raises(EditingConflict, match="RECONCILIATION_REQUIRED"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True,
                           expected_manifest_sha=preview["expected_manifest_sha"])
    env["pub"]._write_source_atomic = original

    pubs = env["pub"].publications.list()["items"]
    assert pubs[0]["status"] == "RECONCILIATION_REQUIRED"
    assert pubs[0]["error_code"] == "LOCAL_WRITE_FAILED"
    # 远端已写新清单，本地权威源仍是旧内容
    assert env["cos"].objects["meta/works.json"].decode("utf-8") != wm.build_works_payload(env["works"])
    assert json.loads(env["source_path"].read_text(encoding="utf-8")) == env["works"]
    # 阻止该作品后续发布
    with pytest.raises(EditingConflict, match="待人工核对|RECONCILIATION|不一致"):
        next_preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True,
                           expected_manifest_sha=next_preview["expected_manifest_sha"])
    # 人工核对：rollback 在待核对状态下可用（远端回到旧 URL）
    roll = env["pub"].rollback(pubs[0]["id"], dry_run=True)
    assert roll["expected_manifest_sha"] == manifest_digest(
        wm.build_works_payload(env["works"]))
    done = env["pub"].rollback(pubs[0]["id"], dry_run=False, confirm_authorized=True,
                               expected_manifest_sha=roll["expected_manifest_sha"])
    assert done["status"] == "ROLLED_BACK" and done["derivative_deleted"] is False
    assert env["cos"].objects["meta/works.json"].decode("utf-8") == wm.build_works_payload(env["works"])
    assert json.loads(env["source_path"].read_text(encoding="utf-8")) == env["works"]
    # 核对落地后可以再次发布
    again = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    result = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                                confirm_authorized=True,
                                expected_manifest_sha=again["expected_manifest_sha"])
    assert result["status"] == "PUBLISHED"


def test_resolve_reconciliation_requires_pending_state(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    done = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                              confirm_authorized=True,
                              expected_manifest_sha=preview["expected_manifest_sha"])
    with pytest.raises(EditingConflict):
        env["pub"].resolve_reconciliation(done["publication_id"], "PUBLISHED")
    with pytest.raises(EditingInvalid):
        env["pub"].resolve_reconciliation(done["publication_id"], "WHATEVER")


def test_publish_blocked_while_manifest_lock_held(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    lock_path = env["root"] / "works-manifest.lock"
    with lock_path.open("a") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with pytest.raises(EditingConflict, match="清单发布锁"):
                env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                                   confirm_authorized=True,
                                   expected_manifest_sha=preview["expected_manifest_sha"])
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def test_publish_blocked_while_production_lock_held(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    with production_lock(env["root"]):
        with pytest.raises(EditingConflict, match="生产锁"):
            env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                               confirm_authorized=True,
                               expected_manifest_sha=preview["expected_manifest_sha"])
    assert env["pub"].publications.list()["total"] == 0


def test_publish_blocked_while_publication_in_flight(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    env["pub"].publications.create(
        env["derivative"]["id"], "cloud_aaa", 0, old_url=preview["old_url"],
        new_url=preview["new_url"], object_key=preview["object_key"],
        expected_manifest_sha=preview["expected_manifest_sha"],
        backup_path="backups/in-flight.json")
    with pytest.raises(EditingConflict, match="进行中的发布记录"):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True,
                           expected_manifest_sha=preview["expected_manifest_sha"])
    assert env["cos"].calls == []


def test_two_concurrent_publishes_only_one_wins(env):
    """第二个发布在锁内重新读取后必须因清单 digest 变化或进行中记录被拒。"""
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    first = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                               confirm_authorized=True,
                               expected_manifest_sha=preview["expected_manifest_sha"])
    assert first["status"] == "PUBLISHED"
    with pytest.raises(EditingConflict):
        env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                           confirm_authorized=True,
                           expected_manifest_sha=preview["expected_manifest_sha"])


# ---------------------------------------------------------------------------
# 4. 回滚
# ---------------------------------------------------------------------------

def test_rollback_restores_old_url_and_keeps_object(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    published = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                                   confirm_authorized=True,
                                   expected_manifest_sha=preview["expected_manifest_sha"])
    pub_id = published["publication_id"]
    # 回滚预演：不写任何东西
    dry = env["pub"].rollback(pub_id, dry_run=True)
    assert dry["dry_run"] is True and dry["old_url"] == env["works"][0]["images"][0]
    assert dry["derivative_deleted"] is False
    digest = dry["expected_manifest_sha"]
    assert digest == manifest_digest(wm.build_works_payload(env["works"]))  # 回到发布前的清单
    calls_before = len(env["cos"].calls)
    result = env["pub"].rollback(pub_id, dry_run=False, confirm_authorized=True,
                                 expected_manifest_sha=digest)
    assert result["status"] == "ROLLED_BACK"
    # 本地权威源与远端清单逐字节回到发布前（imageSources 也随之移除）
    assert json.loads(env["source_path"].read_text(encoding="utf-8")) == env["works"]
    assert env["cos"].objects["meta/works.json"].decode("utf-8") == wm.build_works_payload(env["works"])
    # 不删除成品对象
    assert env["cos"].objects.get(preview["object_key"]) is not None
    assert not any(c.startswith("delete:") for c in env["cos"].calls[calls_before:])
    assert env["pub"].publications.get(pub_id)["status"] == "ROLLED_BACK"


def test_rollback_requires_authorization_digest_and_valid_state(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    published = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                                   confirm_authorized=True,
                                   expected_manifest_sha=preview["expected_manifest_sha"])
    pub_id = published["publication_id"]
    digest = env["pub"].rollback(pub_id, dry_run=True)["expected_manifest_sha"]
    with pytest.raises(PermissionError, match="confirm_authorized"):
        env["pub"].rollback(pub_id, dry_run=False, confirm_authorized=False,
                            expected_manifest_sha=digest)
    with pytest.raises(EditingInvalid, match="expected_manifest_sha"):
        env["pub"].rollback(pub_id, dry_run=False, confirm_authorized=True,
                            expected_manifest_sha=None)
    with pytest.raises(EditingConflict, match="expected_manifest_sha"):
        env["pub"].rollback(pub_id, dry_run=False, confirm_authorized=True,
                            expected_manifest_sha="0" * 64)
    with pytest.raises(EditingNotFound):
        env["pub"].rollback("missing-id", dry_run=True)


def test_rollback_refuses_when_slot_changed_by_other_publication(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    published = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                                   confirm_authorized=True,
                                   expected_manifest_sha=preview["expected_manifest_sha"])
    works = json.loads(env["source_path"].read_text(encoding="utf-8"))
    works[0]["images"][0] = f"{BASE}/nails/{'d' * 64}.jpg"
    env["source_path"].write_text(json.dumps(works), encoding="utf-8")
    with pytest.raises(EditingConflict, match="不能自动回滚"):
        env["pub"].rollback(published["publication_id"], dry_run=True)


def test_publish_then_rollback_then_republish_is_stable(env):
    preview = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    first = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                               confirm_authorized=True,
                               expected_manifest_sha=preview["expected_manifest_sha"])
    digest = env["pub"].rollback(first["publication_id"], dry_run=True)["expected_manifest_sha"]
    env["pub"].rollback(first["publication_id"], dry_run=False, confirm_authorized=True,
                        expected_manifest_sha=digest)
    # 回滚后可以重新发布（同一份预演 digest 又成立）
    again = env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                               confirm_authorized=True,
                               expected_manifest_sha=preview["expected_manifest_sha"])
    assert again["status"] == "PUBLISHED"
    works = json.loads(env["source_path"].read_text(encoding="utf-8"))
    assert works[0]["images"][0] == preview["new_url"]
    assert len(env["pub"].publications.by_work("cloud_aaa")) == 2


def test_publish_second_slot_keeps_first_derivative(env):
    """同一作品两个槽位先后发布不同成品，互不覆盖 imageSources。"""
    service = env["service"]
    task = service.create_task([env["other_sha"]], env["recipe"]["id"], "publish-slot1")
    assert executor.execute_run(env["root"], task["runs"][0])["status"] == "SUCCEEDED"
    other_derivative = service.list_derivatives(env["other_sha"])["items"][0]
    service.review_derivative(other_derivative["id"], "APPROVED")

    first = env["pub"].preview(env["derivative"]["id"], "cloud_aaa", 0)
    env["pub"].publish(env["derivative"]["id"], "cloud_aaa", 0, dry_run=False,
                       confirm_authorized=True,
                       expected_manifest_sha=first["expected_manifest_sha"])
    second = env["pub"].preview(other_derivative["id"], "cloud_aaa", 1)
    assert second["expected_manifest_sha"] != first["expected_manifest_sha"]
    env["pub"].publish(other_derivative["id"], "cloud_aaa", 1, dry_run=False,
                       confirm_authorized=True,
                       expected_manifest_sha=second["expected_manifest_sha"])
    works = json.loads(env["source_path"].read_text(encoding="utf-8"))
    work = works[0]
    assert work["images"][0] == first["new_url"] and work["images"][1] == second["new_url"]
    assert work["imageSources"][0]["derivativeId"] == env["derivative"]["id"]
    assert work["imageSources"][1]["derivativeId"] == other_derivative["id"]
    assert wm.validate_works(works) == []


# ---------------------------------------------------------------------------
# 5. HTTP 接口（发布 / 回滚）
# ---------------------------------------------------------------------------

@pytest.fixture
def api(env, monkeypatch):
    from nail_media.api.routers import editing as editing_router
    from nail_media.service.editing import publication_service as ps

    monkeypatch.setattr(ps, "default_service", lambda root: env["pub"])
    app = create_app(env["root"])
    env["client"] = TestClient(app)
    env["router"] = editing_router
    return env


def test_api_publish_dry_run_then_real_then_rollback(api):
    client = api["client"]
    derivative_id = api["derivative"]["id"]
    dry = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                      json={"work_id": "cloud_aaa", "slot": 0, "dry_run": True},
                      headers=ORIGIN)
    assert dry.status_code == 200
    preview = dry.json()
    assert preview["dry_run"] is True and preview["expected_manifest_sha"]
    assert api["cos"].calls == []

    # 真实发布未带 confirm_authorized → 403
    denied = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                         json={"work_id": "cloud_aaa", "slot": 0, "dry_run": False,
                               "expected_manifest_sha": preview["expected_manifest_sha"]},
                         headers=ORIGIN)
    assert denied.status_code == 403
    # 缺写保护 Origin → 403
    no_origin = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                            json={"work_id": "cloud_aaa", "slot": 0, "dry_run": False,
                                  "confirm_authorized": True,
                                  "expected_manifest_sha": preview["expected_manifest_sha"]})
    assert no_origin.status_code == 403

    real = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                       json={"work_id": "cloud_aaa", "slot": 0, "dry_run": False,
                             "confirm_authorized": True,
                             "expected_manifest_sha": preview["expected_manifest_sha"]},
                       headers=ORIGIN)
    assert real.status_code == 200
    published = real.json()
    assert published["status"] == "PUBLISHED" and published["publication_id"]

    rollback_dry = client.post(
        f"/api/editing/publications/{published['publication_id']}/rollback",
        json={"dry_run": True}, headers=ORIGIN)
    assert rollback_dry.status_code == 200
    digest = rollback_dry.json()["expected_manifest_sha"]
    rolled = client.post(
        f"/api/editing/publications/{published['publication_id']}/rollback",
        json={"dry_run": False, "confirm_authorized": True,
              "expected_manifest_sha": digest}, headers=ORIGIN)
    assert rolled.status_code == 200 and rolled.json()["status"] == "ROLLED_BACK"


def test_api_publish_requires_write_env_and_feature_flag(api, monkeypatch):
    client = api["client"]
    derivative_id = api["derivative"]["id"]
    preview = api["pub"].preview(derivative_id, "cloud_aaa", 0)
    body = {"work_id": "cloud_aaa", "slot": 0, "dry_run": False,
            "confirm_authorized": True, "expected_manifest_sha": preview["expected_manifest_sha"]}
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "0")
    assert client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                       json=body, headers=ORIGIN).status_code == 403
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.delenv("NAIL_MEDIA_EDITING_ENABLED", raising=False)
    disabled = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                           json=body, headers=ORIGIN)
    assert disabled.status_code == 503
    assert disabled.json()["detail"]["code"] == "FEATURE_DISABLED"
    disabled_rollback = client.post("/api/editing/publications/any/rollback",
                                    json={"dry_run": True}, headers=ORIGIN)
    assert disabled_rollback.status_code == 503


def test_api_publish_error_contract(api):
    client = api["client"]
    derivative_id = api["derivative"]["id"]
    # 未知字段 422
    extra = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                        json={"work_id": "cloud_aaa", "slot": 0, "oops": 1}, headers=ORIGIN)
    assert extra.status_code == 422
    # 负 slot 422
    assert client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                       json={"work_id": "cloud_aaa", "slot": -1}, headers=ORIGIN).status_code == 422
    # 未知作品 404 且结构化错误体
    missing = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                          json={"work_id": "cloud_missing", "slot": 0}, headers=ORIGIN)
    assert missing.status_code == 404
    detail = missing.json()["detail"]
    assert set(detail) == {"code", "message", "retryable"}
    assert detail["code"] == "NOT_FOUND" and detail["retryable"] is False
    # slot 越界 422 INVALID
    bad_slot = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                           json={"work_id": "cloud_aaa", "slot": 5}, headers=ORIGIN)
    assert bad_slot.status_code == 422 and bad_slot.json()["detail"]["code"] == "INVALID"
    # 未批准成品 → 409 CONFLICT
    api["service"].review_derivative(derivative_id, "REJECTED", reason="x")
    conflict = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                           json={"work_id": "cloud_aaa", "slot": 0}, headers=ORIGIN)
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "CONFLICT"
    # 环境闸门未开 → 403 FORBIDDEN 带说明
    api["service"].review_derivative(derivative_id, "APPROVED")
    preview = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                          json={"work_id": "cloud_aaa", "slot": 0}, headers=ORIGIN).json()
    import os
    os.environ.pop(REAL_PUBLISH_ENV, None)
    blocked = client.post(f"/api/editing/derivatives/{derivative_id}/publish",
                          json={"work_id": "cloud_aaa", "slot": 0, "dry_run": False,
                                "confirm_authorized": True,
                                "expected_manifest_sha": preview["expected_manifest_sha"]},
                          headers=ORIGIN)
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "FORBIDDEN"
    assert "NAIL_MEDIA_PUBLICATION_ENABLE_REAL" in blocked.json()["detail"]["message"]


def test_api_openapi_includes_publish_and_rollback(api):
    paths = api["client"].get("/openapi.json").json()["paths"]
    assert "/api/editing/derivatives/{derivative_id}/publish" in paths
    assert "/api/editing/publications/{publication_id}/rollback" in paths
    editing_paths = [p for p in paths if p.startswith("/api/editing")]
    # 二期 A07 追加 models 与 plans（create/get/confirm）→ 15 + 4 = 19
    assert len(editing_paths) == 19
    operations = [
        (path, method) for path, item in paths.items() for method in item
        if method in ("get", "post", "put", "delete")
    ]
    # 既有基线 70；DEPLOY-BR-003 追加 GET /api/ai/status → 71；二期 A07 追加 4 个操作 → 75；云端对账追加 2 个操作 → 77
    assert len(operations) == 77


# ---------------------------------------------------------------------------
# 6. 云端删除/孤儿兼容（EDIT1-BR-007）
# ---------------------------------------------------------------------------

def _cloud_env(tmp_path, monkeypatch):
    from nail_media.api.routers import cloud as cloud_router

    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        con.execute("CREATE TABLE image_tags (image_sha TEXT PRIMARY KEY, status TEXT, payload TEXT)")
        con.execute("CREATE TABLE media (payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    service = EditingService(root)
    recipe = service.create_recipe("基础", RECIPE)
    sha = add_asset(root)
    task = service.create_task([sha], recipe["id"], "cloud-1")
    executor.execute_run(root, task["runs"][0])
    derivative = service.list_derivatives(sha)["items"][0]
    service.review_derivative(derivative["id"], "APPROVED")
    source_path = root / "works-source.json"
    works = [make_work("cloud_aaa", sha)]
    source_path.write_text(json.dumps(works, ensure_ascii=False), encoding="utf-8")
    key = derivative_object_key(sha, derivative["output_sha"])
    cos = FakeCos({f"nails/{sha}.jpg": b"orig", key: b"deriv", "nails/orphan.jpg": b"x"})
    works[0] = wm.apply_image_source(
        works[0], 0, source_sha=sha, derivative_id=derivative["id"],
        output_sha=derivative["output_sha"], new_url=f"{BASE}/{key}")
    source_path.write_text(json.dumps(works, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cloud_router, "_source_path", lambda: source_path)
    monkeypatch.setattr(cloud_router, "_build_client", lambda: cos)
    monkeypatch.setattr(cloud_router, "list_remote_keys",
                        lambda prefix="nails/": cos.list_keys(prefix))
    monkeypatch.setattr(cloud_router, "_credentials_configured", lambda: True)
    monkeypatch.setattr(cloud_router, "fetch_deleted_marks", lambda *a, **k: [])
    monkeypatch.setattr(cloud_router, "put_json", lambda client, key, obj: None)
    client = TestClient(create_app(root))
    return {"root": root, "client": client, "cos": cos, "sha": sha, "key": key,
            "source_path": source_path, "works": works, "derivative": derivative}


def test_cloud_objects_protects_referenced_derivative_objects(tmp_path, monkeypatch):
    env = _cloud_env(tmp_path, monkeypatch)
    body = env["client"].get("/api/cloud/objects").json()
    by_key = {item["key"]: item for item in body["objects"]}
    assert by_key[env["key"]]["protected"] is True
    assert by_key[env["key"]]["orphan"] is False
    assert by_key["nails/orphan.jpg"]["orphan"] is True
    assert by_key["nails/orphan.jpg"]["protected"] is False
    # 计数只算真正的孤儿：受保护成品对象永不计入
    orphan_keys = {item["key"] for item in body["objects"] if item["orphan"]}
    assert env["key"] not in orphan_keys
    assert "nails/orphan.jpg" in orphan_keys
    assert body["orphan_count"] == len(orphan_keys)


def test_cloud_delete_rejects_derivative_keys(tmp_path, monkeypatch):
    env = _cloud_env(tmp_path, monkeypatch)
    response = env["client"].post(
        "/api/cloud/delete",
        json={"keys": [env["key"], "nails/orphan.jpg"], "dry_run": True},
        headers=ORIGIN)
    assert response.status_code == 200
    rejected = {r["key"]: r["reason"] for r in response.json()["rejected"]}
    assert env["key"] in rejected and "受保护" in rejected[env["key"]]
    assert response.json()["would_delete"] == 1


def test_permanent_delete_returns_409_when_derivatives_exist(tmp_path, monkeypatch):
    env = _cloud_env(tmp_path, monkeypatch)
    called = {"n": 0}

    def fake_permanent(*args, **kwargs):  # pragma: no cover - 不应被调用
        called["n"] += 1
        return {"dry_run": False}

    from nail_media.api.routers import cloud as cloud_router
    monkeypatch.setattr(cloud_router, "run_permanent_delete", fake_permanent)
    response = env["client"].post(
        "/api/cloud/permanent-delete",
        json={"shas": [env["sha"]], "dry_run": False, "confirm_authorized": True},
        headers=ORIGIN)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "DERIVATIVE_EXISTS" and detail["retryable"] is False
    assert detail["blockers"][0]["sha"] == env["sha"]
    assert detail["blockers"][0]["derivatives"] >= 1
    assert called["n"] == 0

    # dry-run 不 409，返回 blockers 供界面提示
    dry = env["client"].post(
        "/api/cloud/permanent-delete",
        json={"shas": [env["sha"]], "dry_run": True}, headers=ORIGIN)
    assert dry.status_code == 200
    assert dry.json()["blockers"][0]["sha"] == env["sha"]


def test_permanent_delete_allowed_for_source_without_derivatives(tmp_path, monkeypatch):
    env = _cloud_env(tmp_path, monkeypatch)
    from nail_media.api.routers import cloud as cloud_router
    monkeypatch.setattr(cloud_router, "run_permanent_delete",
                        lambda shas, **kw: {"dry_run": True, "would_remove_works": 1})
    other = "b" * 64
    response = env["client"].post(
        "/api/cloud/permanent-delete",
        json={"shas": [other], "dry_run": True}, headers=ORIGIN)
    assert response.status_code == 200 and "blockers" not in response.json()


def test_delete_assets_marks_source_and_skips_derivative_objects(tmp_path, monkeypatch):
    env = _cloud_env(tmp_path, monkeypatch)
    from nail_media.api.routers import cloud as cloud_router
    monkeypatch.setattr(cloud_router, "publish_works",
                        lambda client, payload, key, **kw: {"written": True, "key": key})
    response = env["client"].post(
        "/api/cloud/delete-assets",
        json={"shas": [env["sha"]], "dry_run": False, "confirm_authorized": True},
        headers=ORIGIN)
    assert response.status_code == 200
    # 原图对象删了，成品对象受保护没删
    assert f"nails/{env['sha']}.jpg" not in env["cos"].objects
    assert env["key"] in env["cos"].objects
    # 作品按原图身份被下架
    works = json.loads(env["source_path"].read_text(encoding="utf-8"))
    assert works == []
    # 下架后该原图不得再发布成品（删除标记命中）
    pub = PublicationService(env["root"], source_path=env["source_path"],
                             client_factory=lambda: env["cos"],
                             deleted_marks=lambda base: [{"sha": env["sha"]}],
                             remote_manifest=lambda base: "[]")
    with pytest.raises(EditingNotFound):
        pub.preview(env["derivative"]["id"], "cloud_aaa", 0)


def test_scripts_publish_works_validates_and_uses_lock(tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "publish_works_script", ROOT / "scripts" / "publish_works.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # 非法清单（成品 URL 缺 imageSources）在 dry-run 阶段就被拒绝
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"id": "cloud_1", "images": [
        f"{BASE}/nails/derivatives/{'a' * 64}/{'b' * 64}.webp"]}]), encoding="utf-8")
    assert module.main(["--source", str(bad), "--dry-run"]) == 2

    good = tmp_path / "good.json"
    good.write_text(json.dumps([make_work("cloud_ok", "c" * 64)]), encoding="utf-8")
    assert module.main(["--source", str(good), "--dry-run"]) == 0
    # 真实发布需 --confirm-authorized
    assert module.main(["--source", str(good)]) == 2
    # 锁被占用时拒绝
    lock_dir = module.ROOT / "runtime" / "media-library"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / "works-manifest.lock").open("a") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with pytest.raises(SystemExit) as exc:
                module.run_locked_publish("[]", "meta/works.json", authorized=False,
                                          dry_run=True, root=module.ROOT)
            assert exc.value.code == 2
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
