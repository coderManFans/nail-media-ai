"""EDIT1-BR-009 验收与交付：默认关闭开关、全量回归、交付文档与端到端集成。

单元/集成用例各自隔离在 tmp_path；涉及真实权重的断言在权重缺失时自动 skip；
不联网、不写真实云端、不修改生产库。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nail_media.api.application import create_app
from nail_media.model import editing_schema as schema
from nail_media.repository import editing_migration as migration
from nail_media.repository.editing_common import EditingConflict, EditingInvalid
from nail_media.service.editing import executor
from nail_media.service.editing.editing_service import (
    DEFAULT_PRODUCTION_CONFIG,
    EditingService,
    feature_enabled,
)
from nail_media.service.editing.publication_service import PublicationService
from nail_media.service.editing.tool_registry import TOOLS, recipe_schema
from nail_media.service.cloud import works_manifest as wm

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"Origin": "http://localhost:5173"}
RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.6}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 86, "max_side": 512}},
    ],
}
WRITE_ROUTES = [
    ("post", "/api/editing/recipes", {"name": "x", "recipe": RECIPE}),
    ("post", "/api/editing/tasks", {"source_shas": ["a" * 64], "recipe_id": "r", "request_key": "k"}),
    ("post", "/api/editing/tasks/x/cancel", {}),
    ("post", "/api/editing/runs/x/retry", {"request_key": "k"}),
    ("post", "/api/editing/derivatives/x/review", {"decision": "APPROVED"}),
    ("post", "/api/editing/derivatives/x/publish",
     {"work_id": "cloud_x", "slot": 0, "dry_run": False, "confirm_authorized": True,
      "expected_manifest_sha": "f" * 64}),
    ("post", "/api/editing/publications/x/rollback",
     {"dry_run": False, "confirm_authorized": True, "expected_manifest_sha": "f" * 64}),
]


def textured(seed=7, size=(96, 96)) -> bytes:
    rng = np.random.default_rng(seed)
    width, height = size
    base = np.linspace(25, 215, width, dtype="float32")[None, :, None]
    noise = rng.normal(0, 9, size=(height, width, 1)).astype("float32")
    canvas = np.clip(np.repeat(base, height, axis=0) + noise, 0, 255).astype("uint8")
    buffer = io.BytesIO()
    Image.fromarray(np.repeat(canvas, 3, axis=2)).save(buffer, format="PNG")
    return buffer.getvalue()


def fresh_library(tmp_path) -> Path:
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        con.execute("CREATE TABLE image_tags (image_sha TEXT PRIMARY KEY, status TEXT, payload TEXT)")
        con.execute("CREATE TABLE media (payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    return root


def add_asset(root: Path, seed=7) -> str:
    data = textured(seed=seed)
    sha = hashlib.sha256(data).hexdigest()
    (root / "images").mkdir(exist_ok=True)
    path = root / "images" / f"{sha}.png"
    path.write_bytes(data)
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT OR REPLACE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({"path": str(path), "width": 96, "height": 96})))
    return sha


# ---------------------------------------------------------------------------
# 1. 默认关闭开关
# ---------------------------------------------------------------------------

def test_production_config_declares_editing_disabled():
    config = json.loads(Path(DEFAULT_PRODUCTION_CONFIG).read_text(encoding="utf-8"))
    assert config["editing"] == {"enabled": False}
    assert feature_enabled(DEFAULT_PRODUCTION_CONFIG) is False
    # 其它生产开关保持原样，未被本功能改动
    assert config["collect"] is False


def test_env_override_wins_over_production_config(monkeypatch, tmp_path):
    monkeypatch.delenv("NAIL_MEDIA_EDITING_ENABLED", raising=False)
    assert feature_enabled(DEFAULT_PRODUCTION_CONFIG) is False
    for value in ("1", "true", "TRUE", "yes", "on"):
        monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", value)
        assert feature_enabled(DEFAULT_PRODUCTION_CONFIG) is True
    for value in ("0", "false", "off", ""):
        monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", value)
        assert feature_enabled(DEFAULT_PRODUCTION_CONFIG) is False
    # 配置为开 + 环境变量关 → 环境变量优先
    config = tmp_path / "production.json"
    config.write_text(json.dumps({"editing": {"enabled": True}}), encoding="utf-8")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "0")
    assert feature_enabled(config) is False


def test_feature_disabled_api_is_503_except_capabilities(tmp_path, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_EDITING_ENABLED", raising=False)
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    root = fresh_library(tmp_path)
    client = TestClient(create_app(root))
    caps = client.get("/api/editing/capabilities")
    assert caps.status_code == 200 and caps.json()["enabled"] is False
    assert {t["id"] for t in caps.json()["tools"]} == set(TOOLS)
    for method, path, body in [
        ("post", "/api/editing/recipes", {"name": "x", "recipe": RECIPE}),
        ("get", "/api/editing/recipes", None),
        ("post", "/api/editing/tasks", {"source_shas": ["a" * 64], "recipe_id": "r", "request_key": "k"}),
        ("get", "/api/editing/tasks", None),
        ("post", "/api/editing/derivatives/x/publish", {"work_id": "cloud_x", "slot": 0}),
        ("post", "/api/editing/publications/x/rollback", {"dry_run": True}),
    ]:
        response = (client.post(path, json=body, headers=ORIGIN) if method == "post"
                    else client.get(path))
        assert response.status_code == 503, (path, response.status_code)
        assert response.json()["detail"]["code"] == "FEATURE_DISABLED"
    # 既有只读端点不受开关影响（最小测试库只建了加工相关表，这里取不依赖业务表的端点）
    for path in ("/api/health", "/api/tag-dictionary", "/api/cloud/status"):
        assert client.get(path).status_code == 200, path


def test_enabling_flag_exposes_capabilities_and_recipe_creation(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    root = fresh_library(tmp_path)
    client = TestClient(create_app(root))
    caps = client.get("/api/editing/capabilities").json()
    assert caps["enabled"] is True
    created = client.post("/api/editing/recipes",
                          json={"name": "回归方案", "recipe": RECIPE}, headers=ORIGIN)
    assert created.status_code == 201 and created.json()["recipe"]["steps"] == RECIPE["steps"]


# ---------------------------------------------------------------------------
# 2. 契约基线
# ---------------------------------------------------------------------------

def test_recipe_schema_matches_shared_contract():
    contract = json.loads(
        (ROOT / "sdd/changes/active/CHG-20261223-001-media-editing/contracts/"
         "recipe.schema.json").read_text(encoding="utf-8"))
    # 注册表生成的 schema 与共享契约一致（契约额外带 $schema 声明）
    assert recipe_schema() == {k: v for k, v in contract.items() if k != "$schema"}
    assert contract["$schema"].endswith("2020-12/schema")
    assert set(TOOLS) == {
        "quality_inspect", "crop", "resize", "sharpen", "denoise",
        "super_resolution", "watermark_removal", "text_removal", "smart_crop",
        "background_blur", "background_remove", "display_export"}
    assert len(schema.ERROR_CODES) == 9
    assert schema.RECIPE_VERSION == "1.0"


def test_models_lock_matches_installed_weights_when_present():
    lock = json.loads((ROOT / "models.lock.json").read_text(encoding="utf-8"))
    models = {item["id"]: item for item in lock["models"]}
    assert {"realesrgan_x4plus", "realesrgan_x2plus"} <= set(models)
    for model in models.values():
        assert len(model["sha256"]) == 64
        assert model["license"] == "BSD-3-Clause"
    model_dir = Path(os.environ.get("NAIL_MEDIA_MODEL_DIR",
                                    str(ROOT / "runtime/models/super_resolution")))
    present = [m for m in models.values() if (model_dir / m["filename"]).is_file()]
    if not present:
        pytest.skip("未安装超分权重：真实模型校验留给带权重的环境")
    for model in present:
        path = model_dir / model["filename"]
        assert path.stat().st_size == model["bytes"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == model["sha256"]


def test_http_contract_baseline_and_write_protection(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    root = fresh_library(tmp_path)
    client = TestClient(create_app(root))
    paths = client.get("/openapi.json").json()["paths"]
    operations = [(m, p) for p, item in paths.items() for m in item
                  if m in ("get", "post", "put", "patch", "delete")]
    # 既有基线 70；DEPLOY-BR-003 追加 GET /api/ai/status → 71；二期 A07 追加 4 个操作 → 75；云端对账追加 2 个操作 → 77
    assert len(operations) == 77
    editing_paths = [p for p in paths if p.startswith("/api/editing")]
    assert len(editing_paths) == 19
    # 所有加工写接口缺 Origin 一律 403
    for method, path, body in WRITE_ROUTES:
        response = client.post(path, json=body)
        assert response.status_code == 403, (path, response.status_code)


# ---------------------------------------------------------------------------
# 3. 迁移与 CLI
# ---------------------------------------------------------------------------

def test_fresh_migration_tables_idempotent_and_wal_message(tmp_path):
    root = fresh_library(tmp_path)
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"editing_recipe", "editing_task", "editing_run", "editing_run_step",
            "asset_derivative", "editing_publication"} <= tables
    again = migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    assert again.get("status") in ("noop", "already_applied", "skipped")
    with pytest.raises(migration.MigrationRefused):
        migration.rollback(root / "catalog.sqlite3", confirm="")


def test_cli_help_entrypoints_exit_zero():
    for module in ("nail_media.task.editing_worker", "nail_media.repository.editing_migration",
                   "nail_media.service.editing.publication_service"):
        result = subprocess.run([sys.executable, "-m", module, "--help"],
                                cwd=ROOT, capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, (module, result.stderr[:300])
    script = subprocess.run([sys.executable, "scripts/publish_works.py", "--dry-run"],
                            cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert script.returncode == 0
    payload = json.loads(script.stdout.strip().splitlines()[-1])
    assert payload["dry_run"] is True and payload["written"] is False and payload["works"] > 0


def test_model_setup_script_check_and_unknown_arg(tmp_path):
    script = ROOT / "scripts/editing_model_setup.sh"
    empty = tmp_path / "empty-models"
    env = {**os.environ, "NAIL_MEDIA_MODEL_DIR": str(empty)}
    missing = subprocess.run(["bash", str(script), "--check"], cwd=ROOT,
                             capture_output=True, text=True, env=env, timeout=60)
    assert missing.returncode == 1                     # 缺权重：明确失败，不建目录文件
    assert not empty.exists()
    unknown = subprocess.run(["bash", str(script), "--bogus"], cwd=ROOT,
                             capture_output=True, text=True, timeout=60)
    assert unknown.returncode == 2
    real_dir = ROOT / "runtime/models/super_resolution"
    if not (real_dir / "RealESRGAN_x4plus.pth").is_file():
        pytest.skip("本机未安装超分权重")
    ready = subprocess.run(["bash", str(script), "--check"], cwd=ROOT,
                           capture_output=True, text=True, timeout=60)
    assert ready.returncode == 0


# ---------------------------------------------------------------------------
# 4. 端到端集成（编辑 → 审核 → 发布预演，纯本地）
# ---------------------------------------------------------------------------

def test_end_to_end_edit_review_and_publish_preview(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    root = fresh_library(tmp_path)
    service = EditingService(root)
    sha = add_asset(root)
    recipe = service.create_recipe("回归", RECIPE)
    task = service.create_task([sha], recipe["id"], "reg-1")
    result = executor.execute_run(root, task["runs"][0])
    assert result["status"] == "SUCCEEDED"
    detail = service.get_task(task["id"])
    assert detail["status"] == "SUCCEEDED"
    # 任务列表同样带运行摘要（列表页"成功/失败/已取消"计数来源）
    listed = service.list_tasks()["items"][0]
    assert listed["id"] == task["id"]
    assert [r["status"] for r in listed["runs"]] == ["SUCCEEDED"]
    steps = detail["runs"][0]["steps"]
    assert [s["tool_id"] for s in steps] == ["quality_inspect", "sharpen", "display_export"]
    assert all(s["status"] == "SUCCEEDED" for s in steps)

    derivative = service.list_derivatives(sha)["items"][0]
    assert derivative["review_status"] == "PENDING"
    assert derivative["publication_status"] is None
    assert derivative["quality_report"]["ok"] is True
    assert derivative["quality_report"]["metrics"]["mime"] == "image/webp"
    local = root / derivative["local_path"]
    assert hashlib.sha256(local.read_bytes()).hexdigest() == derivative["output_sha"]

    # 审核：未批准前不能预演发布；拒绝必须写原因
    other = "b" * 64
    base = "https://demo.cos.ap-shanghai.myqcloud.com"
    works = [{"id": "cloud_aaa", "title": "作品", "images": [f"{base}/nails/{sha}.png",
                                                              f"{base}/nails/{other}.jpg"]}]
    source = tmp_path / "works-source.json"
    source.write_text(json.dumps(works, ensure_ascii=False), encoding="utf-8")
    gated = PublicationService(root, source_path=source, client_factory=lambda: None)
    with pytest.raises(EditingConflict, match="APPROVED"):
        gated.preview(derivative["id"], "cloud_aaa", 0)
    with pytest.raises(EditingInvalid, match="原因"):
        service.review_derivative(derivative["id"], "REJECTED")
    service.review_derivative(derivative["id"], "APPROVED")
    assert service.get_derivative(derivative["id"])["review_status"] == "APPROVED"

    # 发布预演：新 URL 写入 imageSources，旧槽位补齐
    pub = PublicationService(root, source_path=source, client_factory=lambda: None)
    preview = pub.preview(derivative["id"], "cloud_aaa", 0)
    assert preview["object_key"] == f"nails/derivatives/{sha}/{derivative['output_sha']}.webp"
    assert preview["new_url"] == f"{base}/{preview['object_key']}"
    assert preview["expected_manifest_sha"] == preview["expected_manifest_sha"].lower()
    assert len(preview["expected_manifest_sha"]) == 64
    # 预演不落任何 journal、不改权威源
    assert pub.publications.list()["total"] == 0
    assert json.loads(source.read_text(encoding="utf-8")) == works
    # 预演后清单校验通过（imageSources 与原图身份一致）
    applied = wm.apply_image_source(
        works[0], 0, source_sha=sha, derivative_id=derivative["id"],
        output_sha=derivative["output_sha"], new_url=preview["new_url"])
    assert wm.validate_works([applied]) == []
    assert wm.source_shas_of_work(applied) == {sha, other}


def test_relative_root_stores_library_relative_paths_and_serves_image(tmp_path, monkeypatch):
    """回归：相对 --root 运行时产物路径曾多一层 root 前缀，导致成品图接口 404。"""
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    root = fresh_library(tmp_path)
    service = EditingService(root)
    sha = add_asset(root, seed=33)
    recipe = service.create_recipe("相对根", RECIPE)
    task = service.create_task([sha], recipe["id"], "rel-root-1")
    monkeypatch.chdir(tmp_path)
    result = executor.execute_run(Path("media-library"), task["runs"][0])
    assert result["status"] == "SUCCEEDED", result
    derivative = service.list_derivatives(sha)["items"][0]
    assert derivative["local_path"].startswith("derivatives/")
    assert (root / derivative["local_path"]).is_file()
    # 产物必须落在 root/derivatives 下，不能在 root 内再套一层 root 名字
    assert not (root / "media-library").exists()
    steps = service.get_task(task["id"])["runs"][0]["steps"]
    assert all(not str(step.get("output_path") or "").startswith("media-library/") for step in steps)
    client = TestClient(create_app(root.resolve()))
    image = client.get(f"/api/editing/derivatives/{derivative['id']}/image")
    assert image.status_code == 200
    assert image.headers["content-type"].startswith("image/")
    assert len(image.content) == derivative["file_size"]


def test_cancel_then_retry_end_to_end(tmp_path):
    root = fresh_library(tmp_path)
    service = EditingService(root)
    sha = add_asset(root, seed=21)
    recipe = service.create_recipe("回归2", RECIPE)
    task = service.create_task([sha], recipe["id"], "reg-cancel")
    service.cancel_task(task["id"])
    out = executor.execute_run(root, task["runs"][0])
    assert out["status"] == "CANCELLED"
    assert service.get_task(task["id"])["status"] == "CANCELLED"
    retried = service.retry_run(task["runs"][0], "reg-retry")
    assert retried["status"] == "QUEUED"
    assert service.get_task(task["id"])["status"] == "QUEUED"
    done = executor.execute_run(root, retried["id"])
    assert done["status"] == "SUCCEEDED"
    detail = service.get_task(task["id"])
    # 历史运行不被改写：取消 + 重试成功 → 任务聚合为 PARTIAL（不是 SUCCEEDED）
    assert detail["status"] == "PARTIAL"
    assert len(detail["runs"]) == 2
    assert {r["status"] for r in detail["runs"]} == {"CANCELLED", "SUCCEEDED"}


# ---------------------------------------------------------------------------
# 5. 交付物与 UI 规范
# ---------------------------------------------------------------------------

def test_docs_editing_documents_operational_gates():
    doc = (ROOT / "docs" / "EDITING.md").read_text(encoding="utf-8")
    for token in [
        "editing", "editing.enabled", "NAIL_MEDIA_EDITING_ENABLED",
        "scripts/editing_model_setup.sh --check", "--download-super-resolution",
        "nail_media.repository.editing_migration", "nail_media.task.editing_worker",
        "NAIL_MEDIA_PUBLICATION_ENABLE_REAL", "expected_manifest_sha",
        "RECONCILIATION_REQUIRED", "rollback", "不删除成品对象",
        "DERIVATIVE_EXISTS", "protected", "WAL", "--max-seconds",
        "4096", "960", "真机 / 人工验收清单",
    ]:
        assert token in doc, token


def test_ui_standards_validator_clean():
    from sdd.scripts.ui_validate import scan

    assert scan(ROOT) == []


def test_evidence_files_exist_for_every_step():
    evidence = ROOT / "sdd/changes/active/CHG-20261223-001-media-editing/evidence"
    for name in ["E01.md", "E02.md", "E03.md", "E04.md", "E05.md",
                 "E06.md", "E07.md", "E08.md", "E09.md"]:
        path = evidence / name
        assert path.is_file(), name
        assert path.stat().st_size > 200, name
