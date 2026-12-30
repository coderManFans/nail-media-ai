"""EDIT1-BR-005 任务运行时：服务层、执行器、质量门、worker、异常与恢复。

全部用 tmp_path 造的临时素材库（真 SQLite + 真小图），不碰生产库、不联网。
真实超分只在权重就绪时跑，否则自动 skip。
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from nail_media.repository import editing_migration as migration
from nail_media.repository.editing_common import EditingConflict, EditingInvalid, EditingNotFound
from nail_media.repository.editing_runs import EditingRuns
from nail_media.repository.editing_tasks import EditingTasks, aggregate_status
from nail_media.service.editing import executor, quality_gate
from nail_media.service.editing import tool_registry as registry
from nail_media.service.editing.editing_service import EditingService, feature_enabled
from nail_media.task import editing_worker
from nail_media.tool.media.editing.common import ToolContext, ToolFailure

ROOT = Path(__file__).resolve().parents[1]
RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.8}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 88, "max_side": 512}},
    ],
}
NOOP_RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0}},
        {"tool": "display_export", "params": {"format": "png", "quality": 90, "max_side": 512}},
    ],
}
SR_RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "super_resolution", "params": {"scale": 2}},
        {"tool": "display_export", "params": {"format": "png", "quality": 90, "max_side": 1024}},
    ],
}


def textured_bytes(size=(96, 96), seed=3) -> bytes:
    import io

    import numpy as np

    rng = np.random.default_rng(seed)
    width, height = size
    base = np.linspace(30, 220, width, dtype="float32")[None, :, None]
    noise = rng.normal(0, 10, size=(height, width, 1)).astype("float32")
    canvas = np.clip(np.repeat(base, height, axis=0) + noise, 0, 255).astype("uint8")
    image = Image.fromarray(np.repeat(canvas, 3, axis=2))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def add_asset(root: Path, payload_bytes: bytes | None = None, *, name: str | None = None) -> str:
    """把一张图登记进 crawler_assets（与真实库一致：images/<basename> + payload.path）。"""
    data = payload_bytes if payload_bytes is not None else textured_bytes()
    sha = hashlib.sha256(data).hexdigest()
    images = root / "images"
    images.mkdir(parents=True, exist_ok=True)
    filename = name or f"{sha}.png"
    path = images / filename
    path.write_bytes(data)
    try:
        with Image.open(path) as image:
            width, height = image.size
    except Exception:                                      # 故意造坏图时仍要能登记
        width, height = 0, 0
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT OR REPLACE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({"path": str(path), "width": width, "height": height})))
    return sha


@pytest.fixture
def library(tmp_path):
    """临时素材库：带 crawler_assets + 已迁移的 6 张编辑表。"""
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    service = EditingService(root)
    return {"root": root, "service": service, "recipe": service.create_recipe("基础", RECIPE)}


def new_task(library, shas=None, *, recipe=None, request_key="req-1", force=False, parent_id=None):
    recipe = recipe or library["recipe"]
    shas = shas or [add_asset(library["root"])]
    return library["service"].create_task(shas, recipe["id"], request_key,
                                          force=force, parent_id=parent_id)


def patch_tool(monkeypatch, tool_id, handler, *, availability=None):
    entry = registry.TOOLS[tool_id]
    replacement = registry.ToolEntry(entry.spec, handler,
                                     availability or entry.availability)
    monkeypatch.setitem(registry.TOOLS, tool_id, replacement)


def derivatives_dir(library) -> Path:
    return library["root"] / "derivatives"


def all_files(folder: Path) -> list[Path]:
    return [p for p in folder.rglob("*") if p.is_file()] if folder.is_dir() else []


# ===========================================================================
# 服务层
# ===========================================================================

def test_feature_flag_defaults_off_and_tolerates_bad_config(tmp_path):
    assert feature_enabled(tmp_path / "missing.json") is False
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert feature_enabled(broken) is False
    off = tmp_path / "off.json"
    off.write_text(json.dumps({"editing": {"enabled": False}}), encoding="utf-8")
    assert feature_enabled(off) is False
    on = tmp_path / "on.json"
    on.write_text(json.dumps({"editing": {"enabled": True}}), encoding="utf-8")
    assert feature_enabled(on) is True
    flag = tmp_path / "flag.json"
    flag.write_text(json.dumps({"editing": True}), encoding="utf-8")
    assert feature_enabled(flag) is True
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"editing": {"enabled": "yes"}}), encoding="utf-8")
    assert feature_enabled(other) is True                     # 非空 truthy 视为开启


def test_capabilities_lists_tools_and_enabled_flag(library, tmp_path):
    payload = library["service"].capabilities()
    assert payload["enabled"] is False                        # 默认关闭
    assert {tool["id"] for tool in payload["tools"]} == {
        "quality_inspect", "crop", "resize", "sharpen", "denoise",
        "super_resolution", "watermark_removal", "text_removal", "smart_crop",
        "background_blur", "background_remove", "display_export"}
    config = tmp_path / "production.json"
    config.write_text(json.dumps({"editing": {"enabled": True}}), encoding="utf-8")
    enabled_service = EditingService(library["root"], config_path=config)
    assert enabled_service.capabilities()["enabled"] is True


def test_create_task_validates_every_input(library):
    service, recipe = library["service"], library["recipe"]
    sha = add_asset(library["root"])
    with pytest.raises(EditingInvalid):
        service.create_task(["not-a-sha"], recipe["id"], "k1")
    with pytest.raises(EditingInvalid):
        service.create_task(["A" * 64], recipe["id"], "k1")          # 必须小写
    with pytest.raises(EditingInvalid):
        service.create_task([], recipe["id"], "k1")
    with pytest.raises(EditingInvalid):
        service.create_task([f"{i:064x}" for i in range(101)], recipe["id"], "k1")
    with pytest.raises(EditingNotFound):
        service.create_task([sha], "missing-recipe", "k1")
    with pytest.raises(EditingInvalid):
        service.create_task(["f" * 64], recipe["id"], "k1")          # 素材不在库
    with pytest.raises(EditingInvalid):
        service.create_task([sha], recipe["id"], "")                 # 空 request_key
    with pytest.raises(EditingInvalid):
        service.create_recipe("坏方案", {"recipe_version": "1.0", "steps": []})
    with pytest.raises(EditingInvalid):
        service.create_recipe("缺导出", {"recipe_version": "1.0",
                                        "steps": [{"tool": "quality_inspect", "params": {}}]})


def test_create_task_is_idempotent_and_conflicts_on_other_content(library):
    sha_a, sha_b = add_asset(library["root"]), add_asset(library["root"], textured_bytes(seed=9))
    service, recipe = library["service"], library["recipe"]
    first = service.create_task([sha_a, sha_b], recipe["id"], "same-key")
    assert first["created"] is True and len(first["runs"]) == 2
    replay = service.create_task([sha_b, sha_a], recipe["id"], "same-key")
    assert replay["created"] is False and replay["id"] == first["id"]
    assert sorted(replay["runs"]) == sorted(first["runs"])
    with pytest.raises(EditingConflict):
        service.create_task([sha_a], recipe["id"], "same-key")
    # 换 request_key 但同输入同方案：execution_key 重复 → 冲突，需要显式 force
    with pytest.raises(EditingConflict, match="execution_key"):
        service.create_task([sha_a, sha_b], recipe["id"], "key-2")
    forced = service.create_task([sha_a, sha_b], recipe["id"], "key-3", force=True)
    assert forced["created"] is True and forced["id"] != first["id"]
    assert set(forced["runs"]).isdisjoint(first["runs"])


def test_create_task_rejects_parent_from_another_source(library):
    sha_a, sha_b = add_asset(library["root"]), add_asset(library["root"], textured_bytes(seed=11))
    task = new_task(library, [sha_a], request_key="parent-base")
    executor.execute_run(library["root"], task["runs"][0])
    derivative = library["service"].list_derivatives(sha_a)["items"][0]
    with pytest.raises(EditingInvalid):
        library["service"].create_task([sha_a, sha_b], library["recipe"]["id"], "with-parent",
                                       parent_id=derivative["id"])
    with pytest.raises(EditingInvalid):
        library["service"].create_task([sha_b], library["recipe"]["id"], "with-parent-2",
                                       parent_id=derivative["id"])


def test_get_task_exposes_runs_and_step_summary(library):
    task = new_task(library)
    executor.execute_run(library["root"], task["runs"][0])
    detail = library["service"].get_task(task["id"])
    assert detail["status"] == "SUCCEEDED" and len(detail["runs"]) == 1
    run = detail["runs"][0]
    assert run["status"] == "SUCCEEDED" and run["fence"] == 1
    assert [step["tool_id"] for step in run["steps"]] == [
        "quality_inspect", "sharpen", "display_export"]
    assert all(step["status"] == "SUCCEEDED" for step in run["steps"])
    assert library["service"].list_tasks(status="SUCCEEDED")["total"] == 1
    with pytest.raises(EditingNotFound):
        library["service"].get_task("missing")


def test_cancel_task_intent_and_terminal_guard(library):
    task = new_task(library)
    cancelled = library["service"].cancel_task(task["id"])
    assert cancelled["cancel_requested"] == 1
    executor.execute_run(library["root"], task["runs"][0])
    with pytest.raises(EditingConflict):
        library["service"].cancel_task(task["id"])               # 已终态


def test_retry_run_reuses_verified_steps_only(library, monkeypatch, tmp_path):
    sha = add_asset(library["root"])
    recipe = library["service"].create_recipe("带超分", SR_RECIPE)
    monkeypatch.setenv("NAIL_MEDIA_MODEL_DIR", str(tmp_path / "no-models"))
    task = library["service"].create_task([sha], recipe["id"], "sr-task")
    failed = executor.execute_run(library["root"], task["runs"][0])
    assert failed["status"] == "FAILED" and failed["error_code"] == "MODEL_UNAVAILABLE"

    service = library["service"]
    retried = service.retry_run(task["runs"][0], "retry-1")
    assert retried["reused_steps"] == 1                       # inspect 已成功，可复用
    assert retried["id"] != task["runs"][0] and retried["status"] == "QUEUED"

    # 恢复权重后执行新运行：只跑失败的步骤
    monkeypatch.delenv("NAIL_MEDIA_MODEL_DIR")
    tool_available = registry.TOOLS["super_resolution"].availability()[0]
    if not tool_available:
        pytest.skip("本机未安装超分权重")
    result = executor.execute_run(library["root"], retried["id"])
    assert result["status"] == "SUCCEEDED" and result["reused_steps"] == 1
    # 原运行仍保留 FAILED 记录：重试成功 = 任务 PARTIAL（不粉饰历史）
    assert service.get_task(task["id"])["status"] == "PARTIAL"

    # 成功运行不可再重试
    with pytest.raises(EditingConflict):
        service.retry_run(retried["id"], "retry-2")


def test_retry_drops_reused_steps_whose_file_was_tampered(library, monkeypatch, tmp_path):
    sha = add_asset(library["root"])
    recipe = library["service"].create_recipe("带超分", SR_RECIPE)
    monkeypatch.setenv("NAIL_MEDIA_MODEL_DIR", str(tmp_path / "no-models"))
    task = library["service"].create_task([sha], recipe["id"], "sr-task-2")
    executor.execute_run(library["root"], task["runs"][0])
    runs = EditingRuns(library["root"] / "catalog.sqlite3")
    steps = runs.get(task["runs"][0])["steps"]
    # inspect 不写文件（output_path 为空）→ 不可复用；人为改成指向被篡改的文件
    step_path = library["root"] / "derivatives" / sha / task["runs"][0] / "tampered.png"
    step_path.parent.mkdir(parents=True, exist_ok=True)
    step_path.write_bytes(b"tampered")
    runs.record_step(task["runs"][0], 0, tool_id="quality_inspect", params={},
                     status="SUCCEEDED", output_sha="a" * 64,
                     output_path=step_path.relative_to(library["root"]).as_posix(), attempts=1)
    retried = library["service"].retry_run(task["runs"][0], "retry-tampered")
    assert retried["reused_steps"] == 0
    assert steps is not None


def test_review_derivative_through_service(library):
    task = new_task(library)
    executor.execute_run(library["root"], task["runs"][0])
    derivative = library["service"].list_derivatives(task_shas(library, task)[0])["items"][0]
    assert derivative["review_status"] == "PENDING"
    with pytest.raises(EditingInvalid):
        library["service"].review_derivative(derivative["id"], "REJECTED")
    rejected = library["service"].review_derivative(derivative["id"], "REJECTED", reason="构图不佳")
    assert rejected["review_status"] == "REJECTED" and rejected["review_reason"] == "构图不佳"
    approved = library["service"].review_derivative(derivative["id"], "APPROVED")
    assert approved["review_status"] == "APPROVED"


def task_shas(library, task):
    return [run["source_sha"] for run in library["service"].get_task(task["id"])["runs"]]


# ===========================================================================
# 执行器：正常路径
# ===========================================================================

def test_execute_run_success_end_to_end(library):
    sha = add_asset(library["root"])
    original = (library["root"] / "images" / f"{sha}.png").read_bytes()
    task = library["service"].create_task([sha], library["recipe"]["id"], "happy")
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "SUCCEEDED" and result["fence"] == 1

    derivative = library["service"].get_derivative(result["derivative_id"])
    assert derivative["review_status"] == "PENDING"
    assert derivative["source_sha"] == sha and derivative["version"] == 1
    assert derivative["derivative_type"] == "edited"
    assert derivative["local_path"].startswith(f"derivatives/{sha}/{task['runs'][0]}/")
    assert derivative["local_path"].endswith(".webp")
    assert derivative["quality_report"]["ok"] is True
    assert derivative["parent_id"] is None
    final = library["root"] / derivative["local_path"]
    assert final.is_file() and final.stat().st_size == derivative["file_size"]
    with Image.open(final) as image:
        assert image.format == "WEBP" and image.size == (derivative["width"], derivative["height"])

    # 原图一个字节都没变
    assert (library["root"] / "images" / f"{sha}.png").read_bytes() == original
    run = EditingRuns(library["root"] / "catalog.sqlite3").get(task["runs"][0])
    assert run["status"] == "SUCCEEDED" and run["lease_until"] is None and run["worker_id"] is None
    assert [step["status"] for step in run["steps"]] == ["SUCCEEDED"] * 3
    assert all(step["output_sha"] for step in run["steps"][1:])
    assert library["service"].get_task(task["id"])["status"] == "SUCCEEDED"


def test_execute_run_noop_step_is_skipped_but_run_succeeds(library):
    sha = add_asset(library["root"])
    recipe = library["service"].create_recipe("无操作", NOOP_RECIPE)
    task = library["service"].create_task([sha], recipe["id"], "noop")
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "SUCCEEDED"
    steps = EditingRuns(library["root"] / "catalog.sqlite3").get(task["runs"][0])["steps"]
    assert [step["status"] for step in steps] == ["SUCCEEDED", "SKIPPED", "SUCCEEDED"]


def test_multi_source_partial_and_failure_aggregation(library):
    good = add_asset(library["root"])
    bad = add_asset(library["root"], textured_bytes(seed=21))
    task = library["service"].create_task([good, bad], library["recipe"]["id"], "mixed")
    # 破坏其中一个原图（SHA 与登记不一致）
    (library["root"] / "images" / f"{bad}.png").write_bytes(b"corrupted")
    outcomes = [executor.execute_run(library["root"], run_id) for run_id in task["runs"]]
    by_status = {item["status"]: item for item in outcomes}
    assert set(by_status) == {"SUCCEEDED", "FAILED"}
    assert by_status["FAILED"]["error_code"] == "INPUT_CHANGED"
    assert library["service"].get_task(task["id"])["status"] == "PARTIAL"
    assert library["service"].list_derivatives(good)["total"] == 1
    assert library["service"].list_derivatives(bad)["total"] == 0


def test_all_runs_failed_marks_task_failed(library):
    sha = add_asset(library["root"])
    task = library["service"].create_task([sha], library["recipe"]["id"], "all-fail")
    (library["root"] / "images" / f"{sha}.png").unlink()
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "FAILED" and result["error_code"] == "INPUT_MISSING"
    assert library["service"].get_task(task["id"])["status"] == "FAILED"
    assert all_files(derivatives_dir(library)) == []


def test_parent_derivative_is_used_as_input_for_next_version(library):
    sha = add_asset(library["root"])
    first = library["service"].create_task([sha], library["recipe"]["id"], "v1")
    executor.execute_run(library["root"], first["runs"][0])
    parent = library["service"].list_derivatives(sha)["items"][0]
    second = library["service"].create_task([sha], library["recipe"]["id"], "v2",
                                            parent_id=parent["id"])
    result = executor.execute_run(library["root"], second["runs"][0])
    assert result["status"] == "SUCCEEDED"
    child = library["service"].get_derivative(result["derivative_id"])
    assert child["parent_id"] == parent["id"] and child["version"] == 2
    run = EditingRuns(library["root"] / "catalog.sqlite3").get(second["runs"][0])
    assert run["input_sha"] == parent["output_sha"]


# ===========================================================================
# 取消
# ===========================================================================

def test_cancel_before_execution_leaves_no_files(library):
    task = new_task(library)
    library["service"].cancel_task(task["id"])
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "CANCELLED"
    assert library["service"].get_task(task["id"])["status"] == "CANCELLED"
    assert all_files(derivatives_dir(library)) == []
    assert library["service"].list_derivatives(task_shas(library, task)[0])["total"] == 0


def test_cancel_mid_run_stops_at_step_boundary_and_never_succeeds(library, monkeypatch):
    task = new_task(library)
    original = registry.TOOLS["sharpen"]
    service = library["service"]

    def cancelling_sharpen(ctx, artifact, params):
        service.cancel_task(task["id"])                        # 在步骤中途提出取消
        return original.handler(ctx, artifact, params)

    patch_tool(monkeypatch, "sharpen", cancelling_sharpen)
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "CANCELLED"
    run = EditingRuns(library["root"] / "catalog.sqlite3").get(task["runs"][0])
    assert run["status"] == "CANCELLED" and run["error_code"] == "CANCELLED"
    statuses = {step["step_no"]: step["status"] for step in run["steps"]}
    assert statuses[0] == "SUCCEEDED"
    assert statuses[1] == "CANCELLED"                          # 步骤中途到达的取消
    assert 2 not in statuses                                   # 导出步骤根本没开始
    assert service.get_task(task["id"])["status"] == "CANCELLED"
    assert service.list_derivatives(task_shas(library, task)[0])["total"] == 0


def test_cancel_token_argument_stops_execution(library):
    task = new_task(library)
    result = executor.execute_run(library["root"], task["runs"][0],
                                  cancel_token=lambda: True)
    assert result["status"] == "CANCELLED"
    assert library["service"].get_task(task["id"])["status"] == "CANCELLED"


def test_cancel_arriving_during_last_step_does_not_mark_success(library, monkeypatch):
    task = new_task(library)
    service = library["service"]
    original = registry.TOOLS["display_export"]

    def cancelling_export(ctx, artifact, params):
        out = original.handler(ctx, artifact, params)
        service.cancel_task(task["id"])                        # 最后一步期间到达
        return out

    patch_tool(monkeypatch, "display_export", cancelling_export)
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "CANCELLED"
    assert service.list_derivatives(task_shas(library, task)[0])["total"] == 0


# ===========================================================================
# 失败分类与重试
# ===========================================================================

def test_transient_failure_retries_then_succeeds(library, monkeypatch):
    task = new_task(library)
    original = registry.TOOLS["sharpen"]
    calls = {"n": 0}

    def flaky(ctx, artifact, params):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ToolFailure("IO_ERROR", "第一次写盘抖动")
        return original.handler(ctx, artifact, params)

    patch_tool(monkeypatch, "sharpen", flaky)
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "SUCCEEDED" and calls["n"] == 2
    step = EditingRuns(library["root"] / "catalog.sqlite3").get(task["runs"][0])["steps"][1]
    assert step["attempts"] == 2 and step["status"] == "SUCCEEDED"


def test_transient_failure_exhausts_two_retries(library, monkeypatch):
    task = new_task(library)
    calls = {"n": 0}

    def always_io(ctx, artifact, params):
        calls["n"] += 1
        raise ToolFailure("IO_ERROR", "持续写盘失败")

    patch_tool(monkeypatch, "sharpen", always_io)
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "FAILED" and result["error_code"] == "IO_ERROR"
    assert calls["n"] == 3                                     # 首次 + 2 次重试
    step = EditingRuns(library["root"] / "catalog.sqlite3").get(task["runs"][0])["steps"][1]
    assert step["attempts"] == 3 and step["error_code"] == "IO_ERROR"
    assert library["service"].list_derivatives(task_shas(library, task)[0])["total"] == 0


def test_timeout_is_transient_and_retry_limit_is_configurable(library, monkeypatch):
    calls = {"n": 0}

    def always_timeout(ctx, artifact, params):
        calls["n"] += 1
        ctx.deadline = time.monotonic() - 1
        ctx.check()
        raise AssertionError("unreachable")

    patch_tool(monkeypatch, "sharpen", always_timeout)
    first = new_task(library, request_key="timeout-0")
    result = executor.execute_run(library["root"], first["runs"][0], max_retries=0)
    assert result["error_code"] == "TIMEOUT" and calls["n"] == 1

    calls["n"] = 0
    second = new_task(library, request_key="timeout-1", force=True)
    result2 = executor.execute_run(library["root"], second["runs"][0], max_retries=1)
    assert result2["error_code"] == "TIMEOUT" and calls["n"] == 2


def test_non_retryable_failures_are_not_retried(library, monkeypatch, tmp_path):
    sha = add_asset(library["root"])
    recipe = library["service"].create_recipe("带超分", SR_RECIPE)
    monkeypatch.setenv("NAIL_MEDIA_MODEL_DIR", str(tmp_path / "no-models"))
    task = library["service"].create_task([sha], recipe["id"], "no-retry")
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "FAILED" and result["error_code"] == "MODEL_UNAVAILABLE"
    steps = EditingRuns(library["root"] / "catalog.sqlite3").get(task["runs"][0])["steps"]
    assert steps[1]["attempts"] == 1

    # INVALID_PARAMS（越界裁剪）也不重试
    bad_recipe = library["service"].create_recipe("越界裁剪", {
        "recipe_version": "1.0",
        "steps": [
            {"tool": "quality_inspect", "params": {}},
            {"tool": "crop", "params": {"x": 5000, "y": 0, "width": 10, "height": 10}},
            {"tool": "display_export", "params": {"format": "webp", "quality": 80, "max_side": 512}},
        ]})
    task2 = library["service"].create_task([sha], bad_recipe["id"], "bad-crop")
    result2 = executor.execute_run(library["root"], task2["runs"][0])
    assert result2["error_code"] == "INVALID_PARAMS"
    steps2 = EditingRuns(library["root"] / "catalog.sqlite3").get(task2["runs"][0])["steps"]
    assert steps2[1]["attempts"] == 1


def test_quality_gate_failure_blocks_the_derivative(library, monkeypatch):
    task = new_task(library)
    original = registry.TOOLS["display_export"]

    def corrupting_export(ctx, artifact, params):
        result = original.handler(ctx, artifact, params)
        (ctx.root / result.artifact.relative_path).write_bytes(b"not an image")
        return result

    patch_tool(monkeypatch, "display_export", corrupting_export)
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "FAILED" and result["error_code"] == "QUALITY_FAILED"
    assert "sha_matches" in result["message"] or "decodable" in result["message"]
    assert library["service"].list_derivatives(task_shas(library, task)[0])["total"] == 0
    assert library["service"].get_task(task["id"])["status"] == "FAILED"


def test_input_changed_during_run_is_detected(library, monkeypatch):
    task = new_task(library)
    original = registry.TOOLS["sharpen"]

    def tampering_sharpen(ctx, artifact, params):
        target = ctx.root / artifact.relative_path
        target.write_bytes(target.read_bytes() + b"\x00")
        return original.handler(ctx, artifact, params)

    patch_tool(monkeypatch, "sharpen", tampering_sharpen)
    result = executor.execute_run(library["root"], task["runs"][0])
    # 篡改后的文件 SHA 变了：步骤执行前/后都能被抓住
    assert result["status"] == "FAILED" and result["error_code"] == "INPUT_CHANGED"
    assert library["service"].list_derivatives(task_shas(library, task)[0])["total"] == 0


def test_execute_run_unknown_or_already_finished_run(library):
    with pytest.raises(EditingNotFound):
        executor.execute_run(library["root"], "missing-run")
    task = new_task(library)
    executor.execute_run(library["root"], task["runs"][0])
    with pytest.raises(EditingConflict):
        executor.execute_run(library["root"], task["runs"][0])   # 已完成不可再次领取


def test_stale_fence_cannot_commit_derivative(library):
    task = new_task(library)
    run_id = task["runs"][0]
    runs = EditingRuns(library["root"] / "catalog.sqlite3")
    stale_fence = runs.claim(run_id, "worker-old", lease_seconds=60)
    # 租约过期 → 另一个 worker 接管，fence 递增
    past = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(timespec="seconds")
    with sqlite3.connect(library["root"] / "catalog.sqlite3") as con:
        con.execute("UPDATE editing_run SET lease_until=? WHERE id=?", (past, run_id))
    fresh_fence = runs.claim(run_id, "worker-new", lease_seconds=60)
    assert (stale_fence, fresh_fence) == (1, 2)
    with pytest.raises(EditingConflict, match="fence"):
        library["service"].derivatives.create_for_run(
            run_id, stale_fence, source_sha=task_shas(library, task)[0], parent_id=None,
            output_sha="a" * 64, derivative_type="edited", local_path="derivatives/x.webp",
            width=10, height=10, file_size=10)
    assert runs.get(run_id)["status"] == "RUNNING"             # 仍归新 worker
    assert not runs.finish(run_id, stale_fence, "SUCCEEDED")
    assert runs.finish(run_id, fresh_fence, "FAILED", error_code="IO_ERROR")


# ===========================================================================
# 质量门单元
# ===========================================================================

def build_artifact(root: Path, relative: str, *, mime: str) -> dict:
    path = root / relative
    with Image.open(path) as image:
        width, height = image.size
    return {"relative_path": relative,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "width": width, "height": height, "mime": mime}


def gate_steps(tools=("quality_inspect", "sharpen", "display_export")) -> list[dict]:
    return [{"step_no": index, "tool_id": tool, "status": "SUCCEEDED",
             "params": {}, "metrics": {}} for index, tool in enumerate(tools)]


def test_quality_gate_passes_a_sound_output(library):
    task = new_task(library)
    result = executor.execute_run(library["root"], task["runs"][0])
    derivative = library["service"].get_derivative(result["derivative_id"])
    sha = task_shas(library, task)[0]
    report = quality_gate.check(library["root"], source_sha=sha, original_sha_before=sha,
                                source_relative_path=f"images/{sha}.png",
                                final_artifact=gate_artifact(library, derivative),
                                recipe=RECIPE, steps=gate_steps())
    assert report["ok"] is True and report["error_code"] is None
    assert {check["name"] for check in report["checks"]} >= {
        "source_sha_unchanged", "steps_complete", "file_exists", "sha_matches",
        "decodable", "dimensions", "format_matches_mime", "transparency", "crop_in_bounds"}


def gate_artifact(library, derivative) -> dict:
    return {"relative_path": derivative["local_path"], "sha256": derivative["output_sha"],
            "width": derivative["width"], "height": derivative["height"], "mime": "image/webp"}


def test_quality_gate_catches_missing_sha_and_source_changes(library, tmp_path):
    sha = add_asset(library["root"])
    artifact = {"relative_path": "derivatives/none.webp", "sha256": "a" * 64,
                "width": 10, "height": 10, "mime": "image/webp"}
    report = quality_gate.check(library["root"], source_sha=sha, original_sha_before=sha,
                                source_relative_path=f"images/{sha}.png",
                                final_artifact=artifact, recipe=RECIPE, steps=[])
    assert report["ok"] is False and report["error_code"] == "QUALITY_FAILED"
    names = {check["name"]: check["ok"] for check in report["checks"]}
    assert names["file_exists"] is False and names["steps_complete"] is False

    # 原图被改动
    good = library["root"] / "images" / f"{sha}.png"
    artifact2 = build_artifact(library["root"], f"images/{sha}.png", mime="image/png")
    report2 = quality_gate.check(library["root"], source_sha=sha,
                                 original_sha_before="b" * 64,
                                 source_relative_path=f"images/{sha}.png",
                                 final_artifact=artifact2, recipe=RECIPE,
                                 steps=gate_steps())
    assert {c["name"]: c["ok"] for c in report2["checks"]}["source_sha_unchanged"] is False
    assert good.is_file()


def test_quality_gate_rejects_path_escape_and_bad_transparency(library, tmp_path):
    sha = add_asset(library["root"])
    outside = tmp_path / "outside.png"
    Image.new("RGBA", (8, 8), (1, 2, 3, 128)).save(outside)
    escape = {"relative_path": "../outside.png", "sha256": hashlib.sha256(
        outside.read_bytes()).hexdigest(), "width": 8, "height": 8, "mime": "image/png"}
    report = quality_gate.check(library["root"], source_sha=sha, original_sha_before=sha,
                                source_relative_path=f"images/{sha}.png",
                                final_artifact=escape, recipe=RECIPE, steps=gate_steps())
    assert report["ok"] is False
    assert any("path_inside_root" in failure for failure in report["failures"])
    assert any("file_exists" in failure for failure in report["failures"])

    # 透明 PNG 冒充 JPEG：格式不符 + 透明通道不允许
    inside = library["root"] / "derivatives" / "alpha.png"
    inside.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (16, 16), (1, 2, 3, 128)).save(inside)
    fake_jpeg = {"relative_path": "derivatives/alpha.png",
                 "sha256": hashlib.sha256(inside.read_bytes()).hexdigest(),
                 "width": 16, "height": 16, "mime": "image/jpeg"}
    report2 = quality_gate.check(library["root"], source_sha=sha, original_sha_before=sha,
                                 source_relative_path=f"images/{sha}.png",
                                 final_artifact=fake_jpeg, recipe=RECIPE, steps=gate_steps())
    checks = {check["name"]: check["ok"] for check in report2["checks"]}
    assert checks["format_matches_mime"] is False and checks["transparency"] is False


def test_quality_gate_detects_crop_out_of_bounds_from_recorded_steps(library):
    sha = add_asset(library["root"])
    path = library["root"] / "images" / f"{sha}.png"
    artifact = build_artifact(library["root"], f"images/{sha}.png", mime="image/png")
    steps = [
        {"step_no": 0, "tool_id": "quality_inspect", "status": "SUCCEEDED", "params": {},
         "metrics": {"width": 96, "height": 96}},
        {"step_no": 1, "tool_id": "crop", "status": "SUCCEEDED",
         "params": {"x": 80, "y": 0, "width": 40, "height": 40}, "metrics": {"width": 40, "height": 40}},
        {"step_no": 2, "tool_id": "display_export", "status": "SUCCEEDED", "params": {},
         "metrics": {"width": 40, "height": 40}},
    ]
    report = quality_gate.check(library["root"], source_sha=sha, original_sha_before=sha,
                                source_relative_path=f"images/{sha}.png",
                                final_artifact=artifact, recipe=RECIPE, steps=steps)
    assert {c["name"]: c["ok"] for c in report["checks"]}["crop_in_bounds"] is False
    assert path.is_file()


def test_quality_gate_warns_but_passes_on_flat_image(library):
    import io

    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (128, 128, 128)).save(buffer, format="PNG")
    sha = add_asset(library["root"], buffer.getvalue())
    artifact = build_artifact(library["root"], f"images/{sha}.png", mime="image/png")
    report = quality_gate.check(library["root"], source_sha=sha, original_sha_before=sha,
                                source_relative_path=f"images/{sha}.png",
                                final_artifact=artifact, recipe=RECIPE,
                                steps=gate_steps())
    assert report["ok"] is True
    assert any("偏模糊" in warning for warning in report["warnings"])
    assert report["metrics"]["brightness"] == pytest.approx(0.502, abs=0.01)


def test_aggregate_status_matrix():
    assert aggregate_status([]) == "QUEUED"
    assert aggregate_status(["RUNNING", "QUEUED"]) == "RUNNING"
    assert aggregate_status(["QUEUED", "QUEUED"]) == "QUEUED"
    assert aggregate_status(["SUCCEEDED", "SUCCEEDED"]) == "SUCCEEDED"
    assert aggregate_status(["SUCCEEDED", "FAILED"]) == "PARTIAL"
    assert aggregate_status(["SUCCEEDED", "CANCELLED"]) == "PARTIAL"
    assert aggregate_status(["FAILED", "FAILED"]) == "FAILED"
    assert aggregate_status(["CANCELLED", "CANCELLED"]) == "CANCELLED"
    assert aggregate_status(["FAILED", "CANCELLED"]) == "FAILED"


# ===========================================================================
# worker：锁、恢复、循环、硬超时、孤儿报告
# ===========================================================================

def test_worker_idle_when_nothing_queued(library):
    result = editing_worker.run_once(library["root"])
    assert result["state"] == "idle" and result["recovered"] == 0


def test_worker_blocked_when_production_lock_is_held(library):
    task = new_task(library)
    lock_path = library["root"] / "production.lock"
    with lock_path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        blocked = editing_worker.run_once(library["root"])
        assert blocked["state"] == "blocked" and blocked["reason"] == "production_lock"
        assert EditingRuns(library["root"] / "catalog.sqlite3").get(task["runs"][0])["status"] == "QUEUED"
    ran = editing_worker.run_once(library["root"])
    assert ran["state"] == "ran" and ran["status"] == "SUCCEEDED"


def test_worker_inherited_lock_fd_is_accepted_and_wrong_fd_reported(library, tmp_path):
    new_task(library)
    lock_path = library["root"] / "production.lock"
    with lock_path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = editing_worker.run_once(library["root"], lock_fd=handle.fileno())
        assert result["state"] == "ran" and result["status"] == "SUCCEEDED"
    other = tmp_path / "other.lock"
    with other.open("a") as foreign:
        fcntl.flock(foreign, fcntl.LOCK_EX | fcntl.LOCK_NB)
        mismatch = editing_worker.run_once(library["root"], lock_fd=foreign.fileno())
        assert mismatch["state"] == "error" and "Inherited lock" in mismatch["error"]


def test_worker_recovers_expired_lease_then_executes(library):
    task = new_task(library)
    run_id = task["runs"][0]
    runs = EditingRuns(library["root"] / "catalog.sqlite3")
    runs.claim(run_id, "dead-worker", lease_seconds=60)        # 模拟崩溃：RUNNING 带租约
    with sqlite3.connect(library["root"] / "catalog.sqlite3") as con:
        past = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat(timespec="seconds")
        con.execute("UPDATE editing_run SET lease_until=? WHERE id=?", (past, run_id))
    result = editing_worker.run_once(library["root"])
    assert result["state"] == "ran" and result["recovered"] == 1
    assert result["status"] == "SUCCEEDED" and result["fence"] == 2
    assert library["service"].get_task(task["id"])["status"] == "SUCCEEDED"


def test_worker_does_not_recover_lease_still_valid(library):
    task = new_task(library)
    runs = EditingRuns(library["root"] / "catalog.sqlite3")
    runs.claim(task["runs"][0], "busy-worker", lease_seconds=600)
    result = editing_worker.run_once(library["root"])
    assert result["state"] == "idle" and result["recovered"] == 0
    assert runs.get(task["runs"][0])["status"] == "RUNNING"


def test_worker_loop_processes_all_then_exits(library, capsys):
    new_task(library, [add_asset(library["root"])], request_key="loop-1")
    new_task(library, [add_asset(library["root"], textured_bytes(seed=31))], request_key="loop-2")
    code = editing_worker.main(["--root", str(library["root"]), "--loop",
                                "--poll-seconds", "0.01"])
    assert code == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert sum(1 for line in lines if line["state"] == "ran") == 2
    assert library["service"].list_tasks(status="SUCCEEDED")["total"] == 2


def test_worker_stop_flag_cancels_instead_of_succeeding(library):
    task = new_task(library)
    editing_worker._STOP.set()
    try:
        result = editing_worker.run_once(library["root"])
    finally:
        editing_worker._STOP.clear()
    assert result["state"] == "ran" and result["status"] == "CANCELLED"
    assert library["service"].get_task(task["id"])["status"] == "CANCELLED"
    assert library["service"].list_derivatives(task_shas(library, task)[0])["total"] == 0


def test_orphan_report_lists_unreferenced_files_without_deleting(library):
    task = new_task(library)
    executor.execute_run(library["root"], task["runs"][0])
    leftover = derivatives_dir(library) / "leftover" / ".tmp-crash.png"
    leftover.parent.mkdir(parents=True, exist_ok=True)
    leftover.write_bytes(b"x")
    report = executor.report_orphans(library["root"])
    assert report["count"] == 1 and report["deleted"] == 0
    assert report["orphans"] == [leftover.relative_to(library["root"]).as_posix()]
    assert leftover.is_file()                                  # 只报告不删除


def test_worker_hard_timeout_kills_process_and_lease_recovers(library, monkeypatch):
    """--max-seconds 到点 SIGKILL 自身：运行留在 RUNNING，租约过期后由下一个 worker 恢复。"""
    task = new_task(library)
    script = """
import sys, time
from nail_media.service.editing import tool_registry as registry
from nail_media.task import editing_worker
original = registry.TOOLS["sharpen"]
def slow(ctx, artifact, params):
    time.sleep(30)
    return original.handler(ctx, artifact, params)
registry.TOOLS["sharpen"] = registry.ToolEntry(original.spec, slow, original.availability)
editing_worker.main(["--root", sys.argv[1], "--once", "--max-seconds", "1"])
"""
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    started = time.monotonic()
    child = subprocess.run([sys.executable, "-c", script, str(library["root"])],
                           capture_output=True, text=True, timeout=60, env=env)
    assert child.returncode == -signal.SIGKILL
    assert time.monotonic() - started < 15
    runs = EditingRuns(library["root"] / "catalog.sqlite3")
    stuck = runs.get(task["runs"][0])
    assert stuck["status"] == "RUNNING" and stuck["lease_until"] is not None
    with sqlite3.connect(library["root"] / "catalog.sqlite3") as con:
        past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat(timespec="seconds")
        con.execute("UPDATE editing_run SET lease_until=? WHERE id=?", (past, stuck["id"]))
    recovered = editing_worker.run_once(library["root"])
    assert recovered["recovered"] == 1 and recovered["status"] == "SUCCEEDED"


def test_local_jobs_runs_editing_worker(library):
    from nail_media.task.local_jobs import Jobs

    new_task(library)
    jobs = Jobs(library["root"])
    started = jobs.start("editing", 1)
    assert started["kind"] == "editing" and started["pid"] > 0
    deadline = time.monotonic() + 60
    status = started
    while time.monotonic() < deadline:
        status = jobs.status()
        if status.get("state") in ("success", "failed", "cancelled"):
            break
        time.sleep(0.3)
    assert status["state"] == "success", status
    assert library["service"].list_tasks(status="SUCCEEDED")["total"] == 1


@pytest.mark.skipif(not registry.TOOLS["super_resolution"].availability()[0],
                    reason="本机未安装 Real-ESRGAN 权重")
def test_super_resolution_run_marks_derivative_upscaled(library):
    sha = add_asset(library["root"], textured_bytes((48, 48)))
    recipe = library["service"].create_recipe("超分", SR_RECIPE)
    task = library["service"].create_task([sha], recipe["id"], "sr-real")
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "SUCCEEDED", result
    derivative = library["service"].get_derivative(result["derivative_id"])
    assert derivative["derivative_type"] == "upscaled"
    assert (derivative["width"], derivative["height"]) == (96, 96)


# ===========================================================================
# 追加异常场景
# ===========================================================================

def test_execute_run_refuses_run_claimed_by_another_worker(library):
    task = new_task(library)
    EditingRuns(library["root"] / "catalog.sqlite3").claim(task["runs"][0], "other", lease_seconds=60)
    with pytest.raises(EditingConflict, match="租约"):
        executor.execute_run(library["root"], task["runs"][0])
    assert library["service"].get_task(task["id"])["status"] == "QUEUED"


def test_corrupt_source_image_fails_without_retry(library):
    sha = add_asset(library["root"], b"definitely not a png")
    task = library["service"].create_task([sha], library["recipe"]["id"], "corrupt")
    result = executor.execute_run(library["root"], task["runs"][0])
    assert result["status"] == "FAILED" and result["error_code"] == "QUALITY_FAILED"
    steps = EditingRuns(library["root"] / "catalog.sqlite3").get(task["runs"][0])["steps"]
    # 输入在进工具前就解不出来：记 FAILED 但 attempts=0（工具从未执行）
    assert steps[0]["attempts"] == 0 and steps[0]["status"] == "FAILED"
    assert steps[0]["error_code"] == "QUALITY_FAILED"
    assert library["service"].list_derivatives(sha)["total"] == 0


def test_commit_on_finished_run_is_refused(library):
    task = new_task(library)
    result = executor.execute_run(library["root"], task["runs"][0])
    sha = task_shas(library, task)[0]
    with pytest.raises(EditingConflict, match="不可提交成品"):
        library["service"].derivatives.create_for_run(
            task["runs"][0], result["fence"], source_sha=sha, parent_id=None,
            output_sha="a" * 64, derivative_type="edited", local_path="derivatives/x.webp",
            width=8, height=8, file_size=8)


def test_tampered_recipe_snapshot_fails_gracefully(library):
    task = new_task(library)
    run_id = task["runs"][0]
    with sqlite3.connect(library["root"] / "catalog.sqlite3") as con:
        con.execute("UPDATE editing_run SET recipe_snapshot=? WHERE id=?",
                    (json.dumps({"recipe_version": "1.0", "steps": []}), run_id))
    result = executor.execute_run(library["root"], run_id)
    assert result["status"] == "FAILED" and result["error_code"] == "QUALITY_FAILED"
    assert library["service"].get_task(task["id"])["status"] == "FAILED"


def test_retry_with_same_request_key_conflicts_and_cancelled_task_blocks_retry(library, monkeypatch, tmp_path):
    sha = add_asset(library["root"])
    recipe = library["service"].create_recipe("带超分", SR_RECIPE)
    monkeypatch.setenv("NAIL_MEDIA_MODEL_DIR", str(tmp_path / "no-models"))
    task = library["service"].create_task([sha], recipe["id"], "sr-retry-key")
    executor.execute_run(library["root"], task["runs"][0])
    service = library["service"]
    first = service.retry_run(task["runs"][0], "same-retry-key")
    assert first["status"] == "QUEUED"
    with pytest.raises(EditingConflict, match="execution_key"):
        service.retry_run(task["runs"][0], "same-retry-key")      # 同键不重复建

    # 任务已请求取消 → 不允许再重试
    service.cancel_task(task["id"])
    with pytest.raises(EditingConflict, match="取消"):
        service.retry_run(task["runs"][0], "another-key")


def test_retry_reuses_two_successful_steps_and_runs_only_the_rest(library, monkeypatch):
    sha = add_asset(library["root"])
    task = library["service"].create_task([sha], library["recipe"]["id"], "reuse-2")
    original = registry.TOOLS["display_export"]
    export_calls = {"n": 0}

    def broken_export(ctx, artifact, params):
        export_calls["n"] += 1
        raise ToolFailure("IO_ERROR", "导出盘满")

    patch_tool(monkeypatch, "display_export", broken_export)
    failed = executor.execute_run(library["root"], task["runs"][0], max_retries=0)
    assert failed["status"] == "FAILED" and export_calls["n"] == 1
    steps = EditingRuns(library["root"] / "catalog.sqlite3").get(task["runs"][0])["steps"]
    assert [step["status"] for step in steps] == ["SUCCEEDED", "SUCCEEDED", "FAILED"]

    # 恢复导出，重试只跑导出步骤
    sharpen_calls = {"n": 0}
    real_sharpen = registry.TOOLS["sharpen"]

    def counting_sharpen(ctx, artifact, params):
        sharpen_calls["n"] += 1
        return real_sharpen.handler(ctx, artifact, params)

    patch_tool(monkeypatch, "sharpen", counting_sharpen)
    patch_tool(monkeypatch, "display_export", original.handler)
    service = library["service"]
    retried = service.retry_run(task["runs"][0], "reuse-2-retry")
    assert retried["reused_steps"] == 2
    result = executor.execute_run(library["root"], retried["id"])
    assert result["status"] == "SUCCEEDED" and result["reused_steps"] == 2
    assert sharpen_calls["n"] == 0                             # 已成功步骤没有重跑
    assert export_calls["n"] == 1                              # 只有新运行的导出
    run = EditingRuns(library["root"] / "catalog.sqlite3").get(retried["id"])
    assert [step["output_sha"] is not None for step in run["steps"]] == [True, True, True]


def test_worker_reports_error_when_database_is_not_migrated(tmp_path):
    root = tmp_path / "bare"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    result = editing_worker.run_once(root)
    assert result["state"] == "error" and "no such table" in result["error"]


def test_quality_gate_rejects_oversized_output(library):
    sha = add_asset(library["root"])
    path = library["root"] / "images" / f"{sha}.png"
    artifact = build_artifact(library["root"], f"images/{sha}.png", mime="image/png")
    artifact["width"] = 5000                                  # 与真实文件尺寸不符
    report = quality_gate.check(library["root"], source_sha=sha, original_sha_before=sha,
                                source_relative_path=f"images/{sha}.png",
                                final_artifact=artifact, recipe=RECIPE, steps=gate_steps())
    checks = {check["name"]: check["ok"] for check in report["checks"]}
    assert checks["dimensions"] is False and report["ok"] is False
    assert path.is_file()


def test_input_sha_check_is_reported_when_provided(library):
    sha = add_asset(library["root"])
    artifact = build_artifact(library["root"], f"images/{sha}.png", mime="image/png")
    report = quality_gate.check(library["root"], source_sha=sha, original_sha_before=sha,
                                source_relative_path=f"images/{sha}.png",
                                final_artifact=artifact, recipe=RECIPE, steps=gate_steps(),
                                input_sha="c" * 64, input_relative_path=f"images/{sha}.png")
    names = {check["name"]: check["ok"] for check in report["checks"]}
    assert names["input_sha_unchanged"] is False
    assert names["source_sha_unchanged"] is True
