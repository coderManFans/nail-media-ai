"""运行执行器（EDIT1-BR-005）：claim/fence、步骤复用、协作式取消、失败分类重试、质量门、原子提交。

不变量：
- 每次执行先 claim 拿到新 fence；提交成品用同一事务核对 fence，旧 worker 无法写入；
- 只有已记 SUCCEEDED/SKIPPED 且文件 SHA 仍匹配的步骤才能复用（重试不重跑已成功步骤）；
- 取消是协作式：只在步骤边界生效，取消的 run 绝不标 SUCCEEDED；
- 只有 transient 错误（TIMEOUT / RESOURCE_BUSY / IO_ERROR）重试，最多 2 次；
  参数非法、缺模型、输入变化等不重试；
- 原图/输入在运行前后都要核验 SHA，变了即 INPUT_CHANGED；
- 崩溃留下的孤儿文件只报告，不删除。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from nail_media.model import editing_schema as schema
from nail_media.model.editing_schema import ImageArtifact
from nail_media.repository.asset_derivatives import AssetDerivatives
from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    connect,
)
from nail_media.repository.editing_runs import EditingRuns
from nail_media.repository.editing_tasks import EditingTasks
from nail_media.service.editing import quality_gate
from nail_media.service.editing import tool_registry as registry
from nail_media.tool.media.editing.common import ToolContext, image_sha

RETRYABLE_CODES = ("TIMEOUT", "RESOURCE_BUSY", "IO_ERROR")
MAX_RETRIES = 2                                            # 最多再试 2 次（共 3 次尝试）
DEFAULT_LEASE_SECONDS = 600
MIME_BY_EXT = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
               ".webp": "image/webp"}


def _decode(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def resolve_source_asset(root: Path, source_sha: str) -> tuple[str, Path]:
    """按 crawler_assets 的 payload 路径定位原图（与 API 一致：root/images/<basename>）。"""
    root = Path(root)
    db_path = root / "catalog.sqlite3"
    with connect(db_path, readonly=True) as db:
        row = db.execute("SELECT payload FROM crawler_assets WHERE sha256=?",
                         (source_sha,)).fetchone()
    if row is None:
        raise EditingNotFound("原图不存在于 crawler_assets")
    payload = _decode(row["payload"]) or {}
    raw_path = payload.get("path") if isinstance(payload, dict) else None
    if not raw_path:
        raise EditingNotFound("原图缺少本地路径")
    name = Path(str(raw_path)).name
    relative = f"images/{name}"
    return relative, root / relative


def _input_descriptor(root: Path, run: dict) -> dict[str, Any]:
    """决定本次运行的输入：父成品优先，否则原图。返回相对路径、绝对路径、期望 SHA。"""
    root = Path(root)
    if run.get("parent_id"):
        derivative = AssetDerivatives(root / "catalog.sqlite3").get(run["parent_id"])
        relative = derivative["local_path"]
        expected = derivative["output_sha"]
        return {"relative_path": relative, "path": root / relative,
                "expected_sha": expected, "source_sha": derivative["source_sha"]}
    relative, path = resolve_source_asset(root, run["source_sha"])
    return {"relative_path": relative, "path": path,
            "expected_sha": run["input_sha"], "source_sha": run["source_sha"]}


class _UndecodableInput(Exception):
    """输入文件存在但解不出图像尺寸（坏图）。"""


def _build_artifact(root: Path, descriptor: dict[str, Any]) -> ImageArtifact:
    path = Path(descriptor["path"])
    if not path.is_file():
        raise EditingInvalid(f"输入文件不存在：{descriptor['relative_path']}")
    try:
        with Image.open(path) as image:
            width, height = image.size
    except Exception as error:                             # noqa: BLE001 - 坏图按质量失败处理
        raise _UndecodableInput(f"输入图片无法解码：{type(error).__name__}") from error
    suffix = path.suffix.lower()
    return ImageArtifact(relative_path=descriptor["relative_path"],
                         sha256=descriptor["expected_sha"], width=width, height=height,
                         mime=MIME_BY_EXT.get(suffix, "image/png"))


def _reusable_artifact(root: Path, step_row: dict | None) -> ImageArtifact | None:
    """已成功步骤能否复用：状态成功、输出路径与 SHA 仍对得上、文件存在。"""
    if not step_row or step_row.get("status") not in ("SUCCEEDED", "SKIPPED"):
        return None
    output_path = step_row.get("output_path")
    output_sha = step_row.get("output_sha")
    if not output_path or not output_sha:
        return None
    path = Path(root) / output_path
    if not path.is_file():
        return None
    if image_sha(path) != output_sha:
        return None
    metrics = _decode(step_row.get("metrics_json")) or {}
    width = int(metrics.get("width") or 0)
    height = int(metrics.get("height") or 0)
    if width <= 0 or height <= 0:
        with Image.open(path) as image:
            width, height = image.size
    suffix = path.suffix.lower()
    return ImageArtifact(relative_path=output_path, sha256=output_sha, width=width, height=height,
                         mime=MIME_BY_EXT.get(suffix, "image/png"))


def _finish_failure(runs: EditingRuns, tasks: EditingTasks, run: dict, fence: int,
                    code: str, message: str) -> dict[str, Any]:
    runs.finish(run["id"], fence, "FAILED", error_code=code)
    tasks.refresh_task(run["task_id"])
    return {"run_id": run["id"], "status": "FAILED", "fence": fence,
            "error_code": code, "message": message}


def _finish_cancelled(runs: EditingRuns, tasks: EditingTasks, run: dict, fence: int) -> dict[str, Any]:
    runs.finish(run["id"], fence, "CANCELLED", error_code="CANCELLED")
    tasks.refresh_task(run["task_id"])
    return {"run_id": run["id"], "status": "CANCELLED", "fence": fence, "error_code": "CANCELLED"}


def execute_run(root, run_id: str, *, worker_id: str = "worker", lease_seconds: int = DEFAULT_LEASE_SECONDS,
                cancel_token: Callable[[], bool] | None = None,
                max_retries: int = MAX_RETRIES,
                ai_reviewer: Callable[..., dict] | None = None) -> dict[str, Any]:
    """领取并执行一条运行，返回结果摘要（不抛业务异常）。"""
    # 统一解析为绝对路径：调用方传入相对 root 时，产物路径仍必须相对素材库根，
    # 否则工作目录拼接会多一层前缀（曾导致 /api/editing/derivatives/{id}/image 404）。
    root = Path(root).resolve()
    db_path = root / "catalog.sqlite3"
    runs, tasks, derivatives = EditingRuns(db_path), EditingTasks(db_path), AssetDerivatives(db_path)

    fence = runs.claim(run_id, worker_id, lease_seconds=lease_seconds)
    run = runs.get(run_id)
    task = tasks.get_task(run["task_id"])["task"]
    recipe = _decode(run["recipe_snapshot"]) or {}
    steps_recipe = list(recipe.get("steps") or [])
    existing_steps = {int(step["step_no"]): step for step in run["steps"]}

    def should_cancel() -> bool:
        if cancel_token is not None and cancel_token():
            return True
        current = tasks.get_task(run["task_id"])["task"]
        return bool(current.get("cancel_requested"))

    if should_cancel():
        return _finish_cancelled(runs, tasks, run, fence)

    # 输入（父成品或原图）与 SHA 核验
    try:
        descriptor = _input_descriptor(root, run)
        if not Path(descriptor["path"]).is_file():
            return _finish_failure(runs, tasks, run, fence, "INPUT_MISSING",
                                   f"输入文件不存在：{descriptor['relative_path']}")
        before_sha = image_sha(Path(descriptor["path"]))
        if before_sha != descriptor["expected_sha"]:
            runs.record_step(run_id, 0, tool_id=steps_recipe[0]["tool"] if steps_recipe else "unknown",
                             params={}, status="FAILED", attempts=0, error_code="INPUT_CHANGED")
            return _finish_failure(runs, tasks, run, fence, "INPUT_CHANGED",
                                   "输入文件 SHA 与登记不一致")
        artifact = _build_artifact(root, descriptor)
    except _UndecodableInput as error:
        if steps_recipe:
            runs.record_step(run_id, 0, tool_id=steps_recipe[0]["tool"], params={},
                             status="FAILED", attempts=0, error_code="QUALITY_FAILED")
        return _finish_failure(runs, tasks, run, fence, "QUALITY_FAILED", str(error))
    except (EditingNotFound, EditingInvalid, OSError) as error:
        code = "INPUT_MISSING" if isinstance(error, (EditingNotFound, OSError)) else "INVALID_PARAMS"
        return _finish_failure(runs, tasks, run, fence, code, str(error))

    work_dir = root / "derivatives" / run["source_sha"] / run_id
    recorded: list[dict[str, Any]] = []
    reused = 0
    for index, step in enumerate(steps_recipe):
        tool_id = step["tool"]
        params = dict(step.get("params") or {})
        if should_cancel():
            runs.record_step(run_id, index, tool_id=tool_id, params=params,
                             status="CANCELLED", attempts=0, error_code="CANCELLED")
            return _finish_cancelled(runs, tasks, run, fence)

        reused_artifact = _reusable_artifact(root, existing_steps.get(index))
        if reused_artifact is not None and params == (_decode(existing_steps[index].get("params_json")) or {}):
            artifact = reused_artifact
            reused += 1
            recorded.append({"step_no": index, "tool_id": tool_id, "params": params,
                             "status": existing_steps[index]["status"],
                             "metrics": _decode(existing_steps[index].get("metrics_json")) or {}})
            continue

        spec = registry.TOOLS.get(tool_id)
        timeout_seconds = spec.spec.timeout_seconds if spec else 30
        attempts = 0
        result = None
        while True:
            attempts += 1
            runs.record_step(run_id, index, tool_id=tool_id, params=params,
                             status="RUNNING", attempts=attempts)
            context = ToolContext(root=root, work_dir=work_dir, step_no=index,
                                  deadline=time.monotonic() + timeout_seconds,
                                  cancel=should_cancel)
            result = registry.execute(tool_id, context, artifact, params)
            if result.status != "FAILED":
                break
            if result.error_code in RETRYABLE_CODES and attempts <= max_retries:
                continue
            break

        if result.status == "FAILED":
            if result.error_code == "CANCELLED":
                runs.record_step(run_id, index, tool_id=tool_id, params=params,
                                 status="CANCELLED", attempts=attempts, error_code="CANCELLED")
                return _finish_cancelled(runs, tasks, run, fence)
            runs.record_step(run_id, index, tool_id=tool_id, params=params, status="FAILED",
                             attempts=attempts, error_code=result.error_code)
            return _finish_failure(runs, tasks, run, fence, result.error_code or "IO_ERROR",
                                   result.message or "步骤失败")

        output = result.artifact or artifact
        status = "SKIPPED" if result.status == "SKIPPED" else "SUCCEEDED"
        metrics = dict(result.metrics)
        metrics.setdefault("width", output.width)
        metrics.setdefault("height", output.height)
        runs.record_step(run_id, index, tool_id=tool_id, params=params, status=status,
                         output_sha=output.sha256,
                         output_path=output.relative_path,
                         metrics=metrics, attempts=attempts)
        artifact = output
        recorded.append({"step_no": index, "tool_id": tool_id, "params": params,
                         "status": status, "metrics": metrics,
                         "output_sha": output.sha256, "output_path": output.relative_path})

    # 取消请求若在最后一步期间到达，也不能把运行标成成功
    if should_cancel():
        return _finish_cancelled(runs, tasks, run, fence)

    # 收尾前的原图核验 + 质量门
    if not Path(descriptor["path"]).is_file() or image_sha(Path(descriptor["path"])) != before_sha:
        return _finish_failure(runs, tasks, run, fence, "INPUT_CHANGED", "运行期间输入被改动")

    step_rows = runs.get(run_id)["steps"]
    # 原图（身份）与本次输入（可能是父成品）分别核对：二者都不能在运行期间被改动
    source_descriptor = _input_descriptor(root, {**run, "parent_id": None,
                                                 "input_sha": run["source_sha"]})
    report = quality_gate.check(root, source_sha=run["source_sha"],
                                original_sha_before=source_descriptor["expected_sha"],
                                source_relative_path=source_descriptor["relative_path"],
                                input_sha=descriptor["expected_sha"],
                                input_relative_path=descriptor["relative_path"],
                                final_artifact=artifact.as_dict(), recipe=recipe,
                                steps=step_rows)
    if not report["ok"]:
        return _finish_failure(runs, tasks, run, fence, "QUALITY_FAILED",
                               "; ".join(report["failures"]) or "质量门未通过")

    derivative_type = "upscaled" if any(step["tool"] == schema.SUPER_RESOLUTION_TOOL
                                        for step in steps_recipe) else "edited"
    final_path = root / artifact.relative_path
    if ai_reviewer is not None:
        try:
            review = ai_reviewer(
                original_path=root / source_descriptor["relative_path"],
                derivative_path=final_path,
                metrics=dict(report.get("metrics") or {}),
            )
        except Exception as error:                         # noqa: BLE001 - AI 评审绝不阻断人工路径
            review = {
                "status": "BLOCKED",
                "error_code": "REVIEWER_ERROR",
                "risk_flags": ["ai_review_unavailable"],
                "recommendation": f"AI 复核异常（{type(error).__name__}），请人工对比原图与成品",
                "attempts": 0,
            }
        report = quality_gate.apply_ai_review(report, review)
    report["reused_steps"] = reused
    try:
        derivative = derivatives.create_for_run(
            run_id, fence, source_sha=run["source_sha"], parent_id=run.get("parent_id"),
            output_sha=artifact.sha256, derivative_type=derivative_type,
            local_path=artifact.relative_path, width=artifact.width, height=artifact.height,
            file_size=final_path.stat().st_size, quality_report=report)
    except EditingConflict as error:
        # fence 丢失/状态变化：另一个 worker 已接管，绝不能覆盖它的结果
        return {"run_id": run_id, "status": "STALE", "fence": fence, "message": str(error)}
    return {"run_id": run_id, "status": "SUCCEEDED", "fence": fence,
            "derivative_id": derivative["id"], "reused_steps": reused,
            "warnings": report["warnings"]}


def report_orphans(root) -> dict[str, Any]:
    """只报告 root/derivatives 下没有被任何登记引用的文件（含 .tmp），不删除。"""
    root = Path(root).resolve()
    referenced: set[str] = set()
    with connect(root / "catalog.sqlite3", readonly=True) as db:
        for row in db.execute("SELECT local_path FROM asset_derivative"):
            referenced.add(row["local_path"])
        for row in db.execute(
                "SELECT output_path FROM editing_run_step WHERE output_path IS NOT NULL"):
            referenced.add(row["output_path"])
    orphans: list[str] = []
    base = root / "derivatives"
    if base.is_dir():
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            if relative not in referenced:
                orphans.append(relative)
    return {"orphans": orphans, "count": len(orphans), "deleted": 0}
