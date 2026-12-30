"""EDIT2-BR-008 真实验收：真实本地模型、样本保真、人工批准与全量回归入口。

- 真实模型用例默认尝试本机 Ollama loopback（127.0.0.1:11434，qwen2.5vl:7b）；
  本机不可用时明确 skip（不得记为通过）；本机可用时必须实际完成一次
  计划生成 → 人工确认 → 任务执行全链路。
- 样本保真/人工批准/离线验收脚本不依赖模型，任何环境都可重复执行。
- 不访问网络、不触碰真实素材库、不自动发布。
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import sqlite3
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from nail_media.repository import editing_migration as migration
from nail_media.repository.editing_common import EditingConflict, connect
from nail_media.service.editing import executor, tool_registry as registry
from nail_media.service.editing.editing_service import EditingService
from nail_media.service.editing.plan_service import PlanService
from nail_media.tool.llm.editing_provider import EditingProvider, EditingProviderError

ROOT = Path(__file__).resolve().parents[1]
MODEL = os.environ.get("NAIL_MEDIA_EDITING_MODEL", "qwen2.5vl:7b")
OLLAMA_URL = os.environ.get("NAIL_MEDIA_EDITING_OLLAMA_URL", "http://127.0.0.1:11434")
FIDELITY_RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "display_export", "params": {"format": "png", "quality": 90, "max_side": 128}},
    ],
}


def fresh_library(tmp_path: Path) -> tuple[Path, str, bytes]:
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        con.execute("CREATE TABLE image_tags (image_sha TEXT PRIMARY KEY, status TEXT, payload TEXT)")
        con.execute("CREATE TABLE media (payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    migration.migrate_phase2(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    rng = np.random.default_rng(20261223)
    arr = rng.integers(30, 225, size=(128, 128, 3), dtype="uint8")
    path = root / "images" / "sample.png"
    path.parent.mkdir(exist_ok=True)
    Image.fromarray(arr, "RGB").save(path, format="PNG")
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute(
            "INSERT OR REPLACE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
            (sha, "00", json.dumps({"path": str(path), "width": 128, "height": 128})))
    return root, sha, data


def live_provider() -> EditingProvider:
    provider = EditingProvider(base_url=OLLAMA_URL, model=MODEL)
    try:
        probe = provider.probe()
    except EditingProviderError as error:
        pytest.skip(f"本机 Ollama 不可用：{error.code}")
    if not probe.get("available"):
        pytest.skip(f"本机模型不可用：{probe.get('reason') or probe.get('code')}")
    return provider


# ---------------------------------------------------------------------------
# 1. 真实本地模型：计划 → 人工确认 → 执行（不自动执行/发布）
# ---------------------------------------------------------------------------

def test_live_local_model_plan_confirm_and_execute(tmp_path):
    provider = live_provider()
    root, sha, original = fresh_library(tmp_path)
    service = PlanService(root, provider=provider)
    started = time.time()
    accepted = service.create_plan(sha, "把图片锐化一点并导出 WebP")
    assert accepted["status"] == "PROPOSED"
    outcome = service.process_plan(accepted["id"])
    assert outcome["state"] == "planned", outcome
    elapsed = time.time() - started
    assert elapsed <= 90, f"本地模型规划超时：{elapsed:.2f}s"
    plan = outcome["plan"]
    assert plan["status"] == "PROPOSED"
    assert registry.validate_recipe(plan["recipe"]) == plan["recipe"]
    steps = [step["tool"] for step in plan["recipe"]["steps"]]
    assert steps[0] == "quality_inspect" and steps[-1] == "display_export"
    assert "manual_confirmation_required" in plan["risk_flags"]
    assert plan["model_id"] == MODEL
    assert len(plan["model_digest"]) == 64 and len(plan["skill_digest"]) == 64
    with connect(root / "catalog.sqlite3", readonly=True) as db:
        row = db.execute("SELECT context_json FROM editing_plan WHERE id=?",
                         (accepted["id"],)).fetchone()
        context = json.loads(row[0])
    metrics = context["provider_metrics"]
    assert 0 < int(metrics["prompt_eval_count"]) <= 5000
    assert int(metrics["eval_count"]) <= 1200
    serialized = json.dumps(context, ensure_ascii=False)
    assert "thinking" not in serialized and "reasoning" not in serialized
    assert "http://" not in serialized and "11434" not in serialized
    assert context["attempts"] <= 2

    # 确认只创建任务，不自动执行或发布
    confirmed = service.confirm_plan(accepted["id"], plan["recipe"], "accept-confirm-1")
    assert confirmed["created"] is True and confirmed["status"] == "QUEUED"
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM asset_derivative").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM editing_run WHERE status='SUCCEEDED'").fetchone()[0] == 0
        run_id = con.execute("SELECT id FROM editing_run WHERE task_id=?",
                             (confirmed["task_id"],)).fetchone()[0]
    # 重复确认幂等；变更 recipe 冲突
    again = service.confirm_plan(accepted["id"], plan["recipe"], "accept-confirm-1")
    assert again["created"] is False and again["task_id"] == confirmed["task_id"]
    changed = {**plan["recipe"], "steps": [
        plan["recipe"]["steps"][0],
        {"tool": "sharpen", "params": {"amount": 0.1}},
        plan["recipe"]["steps"][-1]]}
    with pytest.raises(EditingConflict):
        service.confirm_plan(accepted["id"], changed, "accept-confirm-1")

    result = executor.execute_run(root, run_id)
    assert result["status"] == "SUCCEEDED", result
    editing = EditingService(root)
    derivative = editing.get_derivative(result["derivative_id"])
    assert derivative["review_status"] == "PENDING"
    assert derivative["publication_status"] is None
    assert hashlib.sha256((root / "images" / "sample.png").read_bytes()).hexdigest() == sha
    assert (root / "images" / "sample.png").read_bytes() == original
    # 人工批准是显式独立动作，批准后也不会自动发布
    editing.review_derivative(derivative["id"], "APPROVED")
    approved = editing.get_derivative(derivative["id"])
    assert approved["review_status"] == "APPROVED"
    assert approved["publication_status"] is None


# ---------------------------------------------------------------------------
# 2. 样本保真与人工批准门槛（纯本地、可重复）
# ---------------------------------------------------------------------------

def test_sample_fidelity_lossless_export_and_original_intact(tmp_path):
    root, sha, original = fresh_library(tmp_path)
    service = EditingService(root)
    recipe = service.create_recipe("保真验收", FIDELITY_RECIPE)
    task = service.create_task([sha], recipe["id"], "fidelity-1")
    result = executor.execute_run(root, task["runs"][0])
    assert result["status"] == "SUCCEEDED", result
    derivative = service.get_derivative(result["derivative_id"])
    with Image.open(io.BytesIO(original)) as before, \
            Image.open(root / derivative["local_path"]) as after:
        assert after.size == before.size == (128, 128)
        assert np.array_equal(np.asarray(before.convert("RGB")),
                              np.asarray(after.convert("RGB")))
    assert hashlib.sha256((root / "images" / "sample.png").read_bytes()).hexdigest() == sha
    assert (root / "images" / "sample.png").read_bytes() == original
    assert derivative["review_status"] == "PENDING"
    assert derivative["publication_status"] is None
    # 审批必须有原因才能拒绝；批准后仍不自动发布
    from nail_media.service.editing.editing_service import EditingService as ES
    with pytest.raises(Exception):
        ES(root).review_derivative(derivative["id"], "REJECTED")
    ES(root).review_derivative(derivative["id"], "APPROVED")
    assert ES(root).get_derivative(derivative["id"])["publication_status"] is None


# ---------------------------------------------------------------------------
# 3. 验收脚本与离线结构检查
# ---------------------------------------------------------------------------

def test_evaluation_harness_sample_fidelity_offline():
    script = ROOT / "evaluation" / "editing" / "run_acceptance.py"
    assert script.is_file()
    spec = importlib.util.spec_from_file_location("editing_acceptance", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    report = module.run(OLLAMA_URL, MODEL, "把图片锐化一点并导出 WebP", skip_live=True)
    assert report["ok"] is True
    assert report["steps"] == {"sample_fidelity": "PASS"}
    assert "error" not in report


def test_phase2_cli_entrypoints_exit_zero():
    import subprocess
    import sys

    for args in (
        [sys.executable, "-m", "nail_media.task.editing_worker", "--help"],
        [sys.executable, "-m", "nail_media.repository.editing_migration", "--help"],
        [sys.executable, "evaluation/editing/run_acceptance.py", "--help"],
    ):
        result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, (args, result.stderr[:300])
