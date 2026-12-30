"""第2期 A08 真实验收脚本（EDIT2-BR-008）。

在临时隔离库中使用真实本机 Ollama loopback 模型完成：
1) 计划受理（只探测 digest，不同步调用模型）；
2) worker 在 production_lock 下生成 recipe（结构化校验、上下文预算）；
3) 人工确认生成任务并执行（不自动发布、不自动批准）；
4) 样本保真：原图 SHA 不变，无损导出像素一致，成品审核状态 PENDING。

不访问网络、不触碰真实素材库；如本机模型不可用则退出码 1（不伪装通过）。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nail_media.repository import editing_migration as migration  # noqa: E402
from nail_media.service.editing import executor  # noqa: E402
from nail_media.service.editing.editing_service import EditingService  # noqa: E402
from nail_media.service.editing.plan_service import PlanService  # noqa: E402
from nail_media.tool.llm.editing_provider import EditingProvider  # noqa: E402

FIDELITY_RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "display_export", "params": {"format": "png", "quality": 90, "max_side": 128}},
    ],
}


def fresh_library(base: Path) -> tuple[Path, str, bytes]:
    root = base / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        con.execute("CREATE TABLE image_tags (image_sha TEXT PRIMARY KEY, status TEXT, payload TEXT)")
        con.execute("CREATE TABLE media (payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=base / "backups")
    migration.migrate_phase2(root / "catalog.sqlite3", root=root, backup_dir=base / "backups")

    rng = np.random.default_rng(20261223)
    arr = rng.integers(30, 225, size=(128, 128, 3), dtype="uint8")
    image = Image.fromarray(arr, "RGB")
    path = root / "images" / "sample.png"
    path.parent.mkdir(exist_ok=True)
    image.save(path, format="PNG")
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute(
            "INSERT OR REPLACE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
            (sha, "00", json.dumps({"path": str(path), "width": 128, "height": 128})))
    return root, sha, data


def run(url: str, model: str, request_text: str, *, skip_live: bool = False) -> dict:
    report: dict = {"model": model, "live": not skip_live, "steps": {}}
    with tempfile.TemporaryDirectory(prefix="nail-editing-a08-") as tmp:
        root, sha, original = fresh_library(Path(tmp))
        if not skip_live:
            provider = EditingProvider(base_url=url, model=model)
            probe = provider.probe()
            report["probe"] = {key: probe.get(key) for key in (
                "id", "available", "digest", "code", "reason")}
            if not probe.get("available"):
                report["error"] = "本地模型不可用"
                return report
            report["steps"]["probe"] = "PASS"

            plans = PlanService(root, provider=provider)
            accepted = plans.create_plan(sha, request_text)
            report["plan_id"] = accepted["id"]
            report["steps"]["accept"] = "PASS"
            started = time.time()
            outcome = plans.process_plan(accepted["id"])
            report["elapsed_seconds"] = round(time.time() - started, 2)
            if outcome.get("state") != "planned":
                report["error"] = f"规划失败：{outcome}"
                return report
            plan = outcome["plan"]
            report["risk_flags"] = plan.get("risk_flags") or []
            report["model_id"] = plan.get("model_id")
            report["skill_digest"] = plan.get("skill_digest")
            report["recipe"] = plan.get("recipe")
            report["steps"]["plan"] = "PASS"

            confirmed = plans.confirm_plan(accepted["id"], plan["recipe"], "accept-confirm-1")
            task = plans.get_plan(accepted["id"])
            report["task_id"] = confirmed["task_id"]
            report["steps"]["confirm"] = "PASS" if task.get("status") == "CONFIRMED" else "FAIL"
            with sqlite3.connect(root / "catalog.sqlite3") as con:
                runs = con.execute(
                    "SELECT id FROM editing_run WHERE task_id=?", (confirmed["task_id"],)).fetchall()
            result = executor.execute_run(root, runs[0][0])
            report["run_status"] = result.get("status")
            if result.get("status") != "SUCCEEDED":
                report["error"] = f"任务执行失败：{result}"
                return report
            report["steps"]["execute"] = "PASS"
            if hashlib.sha256((root / "images" / "sample.png").read_bytes()).hexdigest() != sha:
                report["error"] = "原图被修改"
                return report
            report["steps"]["original_unchanged"] = "PASS"
            service = EditingService(root)
            derivative = service.list_derivatives(sha)["items"][0]
            report["derivative"] = {
                "id": derivative["id"], "review_status": derivative["review_status"],
                "publication_status": derivative.get("publication_status"),
            }
            if derivative["review_status"] != "PENDING" or derivative.get("publication_status"):
                report["error"] = "成品不应自动批准或发布"
                return report
            report["steps"]["no_auto_publish"] = "PASS"

        # 样本保真（纯本地无损导出，不依赖模型）
        service = EditingService(root)
        recipe = service.create_recipe("保真验收", FIDELITY_RECIPE)
        task = service.create_task([sha], recipe["id"], "accept-fidelity-1")
        result = executor.execute_run(root, task["runs"][0])
        if result.get("status") != "SUCCEEDED":
            report["error"] = f"保真任务失败：{result}"
            return report
        derivative = service.get_derivative(result["derivative_id"])
        with Image.open(io.BytesIO(original)) as before, \
                Image.open(root / derivative["local_path"]) as after:
            if not np.array_equal(np.asarray(before.convert("RGB")),
                                  np.asarray(after.convert("RGB"))):
                report["error"] = "无损导出像素与原图不一致"
                return report
        if hashlib.sha256((root / "images" / "sample.png").read_bytes()).hexdigest() != sha:
            report["error"] = "保真任务后原图被修改"
            return report
        report["steps"]["sample_fidelity"] = "PASS"
        report["ok"] = all(value == "PASS" for value in report["steps"].values())
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="美甲加工第2期真实验收")
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="qwen2.5vl:7b")
    parser.add_argument("--request", default="把图片锐化一点并导出 WebP")
    parser.add_argument("--output", default="")
    args = parser.parse_args()
    report = run(args.url, args.model, args.request)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
