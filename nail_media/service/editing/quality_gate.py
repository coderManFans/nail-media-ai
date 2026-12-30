"""质量门禁（EDIT1-BR-005）：成品登记前的硬检查 + 仅提示的质量指标。

硬检查（任一不过 → ok=False，error_code=QUALITY_FAILED）：
- 原图与本次输入在运行期间未被改动；
- 成品文件存在、SHA 与步骤登记一致、可解码；
- 尺寸与登记一致且在输出预算内（4096 边长 / 16MP）；
- 容器格式与 mime 一致，透明图不得是 JPEG；
- 裁剪矩形在当步输入图像内；步骤链覆盖方案且最后一步是 display_export。

软指标（亮度/模糊度）只写进 warnings，作为人工审核提示，不自动判定款式对错，
也不替代人工 APPROVED。
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Mapping, Sequence

from PIL import Image

from nail_media.model import editing_schema as schema

FORMAT_BY_MIME = {"image/webp": "WEBP", "image/png": "PNG", "image/jpeg": "JPEG"}
MIN_BLUR_HINT = 5.0
LOW_BRIGHTNESS_HINT = 0.08
HIGH_BRIGHTNESS_HINT = 0.95


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve(root: Path, relative_path: str) -> Path:
    candidate = Path(relative_path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("路径必须位于素材库内")
    root = root.resolve()
    path = (root / candidate)
    if path.is_symlink():
        raise ValueError("不接受 symlink")
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("路径逃出素材库")
    return resolved


def _blur_and_brightness(image: Image.Image) -> tuple[float, float]:
    gray = image.convert("L")
    histogram = gray.histogram()
    total = sum(histogram) or 1
    brightness = sum(index * count for index, count in enumerate(histogram)) / total / 255.0
    try:
        import numpy as np
    except ImportError:                                    # pragma: no cover - numpy 为可选项
        return 0.0, brightness
    array = np.asarray(gray, dtype="float32")
    if array.shape[0] < 3 or array.shape[1] < 3:
        return 0.0, brightness
    lap = (
        np.roll(array, 1, 0) + np.roll(array, -1, 0)
        + np.roll(array, 1, 1) + np.roll(array, -1, 1) - 4.0 * array
    )[1:-1, 1:-1]
    return float(lap.var()), brightness


def check(root: Path, *, source_sha: str, original_sha_before: str | None,
          source_relative_path: str, final_artifact: Mapping[str, Any],
          recipe: Mapping[str, Any], steps: Sequence[Mapping[str, Any]],
          input_sha: str | None = None, input_relative_path: str | None = None) -> dict[str, Any]:
    """执行门禁检查，返回 {ok, error_code, checks, warnings, metrics}。

    `original_sha_before` 是**原图**运行前的 SHA（必须与 `source_sha` 一致）；
    当本次运行的输入是父成品时，另用 `input_sha`/`input_relative_path` 核对输入文件未变。
    """
    root = Path(root)
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []
    metrics: dict[str, Any] = {}

    def record(name: str, ok: bool, detail: str = "") -> bool:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    # 1) 原图/输入未被改动
    original_ok = False
    try:
        source_path = _resolve(root, source_relative_path)
        original_ok = source_path.is_file() and (
            original_sha_before is None
            or (file_sha256(source_path) == original_sha_before
                and original_sha_before == source_sha)
        )
        record("source_sha_unchanged", original_ok,
               "" if original_ok else "原图 SHA 与运行前不一致或被改动")
    except (ValueError, OSError) as error:
        record("source_sha_unchanged", False, str(error))

    # 1b) 输入（父成品或原图）未被改动
    if input_relative_path and input_sha:
        input_ok = False
        try:
            input_path = _resolve(root, input_relative_path)
            input_ok = input_path.is_file() and file_sha256(input_path) == input_sha
            record("input_sha_unchanged", input_ok,
                   "" if input_ok else "输入文件 SHA 与登记不一致或被改动")
        except (ValueError, OSError) as error:
            record("input_sha_unchanged", False, str(error))

    # 2) 步骤链
    recipe_steps = list(recipe.get("steps") or [])
    chain_ok = len(steps) == len(recipe_steps) and bool(steps)
    if chain_ok:
        last = steps[-1]
        chain_ok = (last.get("status") in ("SUCCEEDED", "SKIPPED")
                    and last.get("tool_id") == schema.EXPORT_TOOL
                    and all(step.get("status") in ("SUCCEEDED", "SKIPPED") for step in steps))
    record("steps_complete", chain_ok,
           "" if chain_ok else "步骤未全部成功或以非 display_export 结束")

    # 3) 成品文件存在 / SHA / 可解码 / 尺寸 / 格式
    relative = str(final_artifact.get("relative_path") or "")
    expected_sha = str(final_artifact.get("sha256") or "")
    file_exists = False
    sha_ok = False
    decodable = False
    dimensions_ok = False
    format_ok = False
    transparency_ok = False
    image = None
    path = None
    try:
        path = _resolve(root, relative)
        file_exists = path.is_file()
    except (ValueError, OSError) as error:
        record("path_inside_root", False, str(error))
    record("file_exists", file_exists, "" if file_exists else f"成品文件不存在：{relative}")

    if file_exists and path is not None:
        actual_sha = file_sha256(path)
        sha_ok = bool(expected_sha) and actual_sha == expected_sha
        record("sha_matches", sha_ok, "" if sha_ok else f"文件 SHA {actual_sha[:12]}… 与登记不符")
        try:
            with Image.open(path) as raw:
                raw.load()
                image = raw.copy()
                container = (raw.format or "").upper()
            decodable = True
        except Exception as error:                          # noqa: BLE001 - 任何解码失败都算不通过
            record("decodable", False, f"无法解码：{type(error).__name__}")
        if decodable and image is not None:
            record("decodable", True)
            width, height = image.size
            expect_mime = str(final_artifact.get("mime") or "")
            dimensions_ok = (
                width == int(final_artifact.get("width") or 0)
                and height == int(final_artifact.get("height") or 0)
                and max(width, height) <= schema.MAX_OUTPUT_SIDE
                and width * height <= schema.MAX_OUTPUT_PIXELS
            )
            record("dimensions", dimensions_ok,
                   "" if dimensions_ok else f"尺寸 {width}x{height} 与登记或预算不符")
            format_ok = FORMAT_BY_MIME.get(expect_mime) == container
            record("format_matches_mime", format_ok,
                   "" if format_ok else f"容器 {container} 与 mime {expect_mime} 不符")
            has_alpha = image.mode in ("RGBA", "LA") or (
                image.mode == "P" and "transparency" in image.info)
            transparency_ok = not (expect_mime == "image/jpeg" and has_alpha)
            record("transparency", transparency_ok,
                   "" if transparency_ok else "JPEG 不允许带透明通道")
            blur, brightness = _blur_and_brightness(image)
            metrics = {
                "width": width,
                "height": height,
                "bytes": path.stat().st_size,
                "mode": image.mode,
                "mime": expect_mime,
                "blur": round(blur, 2),
                "brightness": round(brightness, 4),
            }
            if blur < MIN_BLUR_HINT:
                warnings.append(f"成品偏模糊（拉普拉斯方差 {blur:.1f}），请人工确认")
            if brightness < LOW_BRIGHTNESS_HINT:
                warnings.append(f"成品偏暗（平均亮度 {brightness:.2f}），请人工确认")
            if brightness > HIGH_BRIGHTNESS_HINT:
                warnings.append(f"成品偏亮（平均亮度 {brightness:.2f}），请人工确认")

    # 4) 裁剪矩形必须在当步输入内（用上一步登记尺寸串起来校）
    crop_ok = True
    crop_detail = ""
    previous = (int(final_artifact.get("width") or 0), int(final_artifact.get("height") or 0))
    dims_by_step: list[tuple[int, int]] = []
    for step in steps:
        params = step.get("params") or {}
        if isinstance(params, str):
            import json

            params = json.loads(params or "{}")
        tool_id = step.get("tool_id")
        if tool_id == "crop" and dims_by_step:
            upper_w, upper_h = dims_by_step[-1]
            rect_ok = (
                int(params.get("x", -1)) >= 0 and int(params.get("y", -1)) >= 0
                and int(params.get("width", 0)) > 0 and int(params.get("height", 0)) > 0
                and int(params.get("x", 0)) + int(params.get("width", 0)) <= upper_w
                and int(params.get("y", 0)) + int(params.get("height", 0)) <= upper_h
            )
            if not rect_ok:
                crop_ok = False
                crop_detail = f"步骤 {step.get('step_no')} 裁剪矩形超出输入 {upper_w}x{upper_h}"
                break
        metrics_step = step.get("metrics") or step.get("metrics_json") or {}
        if isinstance(metrics_step, str):
            import json

            metrics_step = json.loads(metrics_step or "{}")
        if isinstance(metrics_step, Mapping) and metrics_step.get("width") and metrics_step.get("height"):
            dims_by_step.append((int(metrics_step["width"]), int(metrics_step["height"])))
        elif tool_id == schema.EXPORT_TOOL and image is not None:
            dims_by_step.append(image.size)
        elif tool_id == "quality_inspect" and metrics_step.get("width"):
            dims_by_step.append((int(metrics_step["width"]), int(metrics_step["height"])))
    record("crop_in_bounds", crop_ok, crop_detail)

    hard_failures = [check for check in checks if not check["ok"]]
    return {
        "ok": not hard_failures,
        "error_code": None if not hard_failures else "QUALITY_FAILED",
        "checks": checks,
        "warnings": warnings,
        "metrics": metrics,
        "failures": [f"{item['name']}: {item['detail']}" for item in hard_failures],
    }


AI_REVIEW_ALLOWED_KEYS = (
    "status", "error_code", "risk_flags", "recommendation", "reasons", "suggestions",
    "model_id", "model_digest", "skill_digest", "attempts",
)


def apply_ai_review(report: Mapping[str, Any], review: Mapping[str, Any] | None) -> dict[str, Any]:
    """把 AI 复核结果并入质量报告：只记录风险/建议，不改变审核状态或硬门禁结果。

    - 只拷贝白名单字段，丢弃 review_status/approved 等任何试图自动审批的字段；
    - OK：风险标记与建议写入 warnings；BLOCKED：明确提示 AI 不可用需人工复核；
    - `ok`（硬质量门禁）保持原值，成品仍由仓储初始化为 PENDING。
    """
    merged = dict(report)
    merged["warnings"] = list(report.get("warnings") or [])
    merged["checks"] = list(report.get("checks") or [])
    merged["metrics"] = dict(report.get("metrics") or {})
    merged["failures"] = list(report.get("failures") or [])
    if not isinstance(review, Mapping):
        return merged
    ai: dict[str, Any] = {}
    for key in AI_REVIEW_ALLOWED_KEYS:
        if key in review:
            ai[key] = review[key]
    flags = ai.get("risk_flags")
    flags = [str(flag) for flag in flags if str(flag).strip()] if isinstance(flags, list) else []
    ai["risk_flags"] = flags
    status = str(ai.get("status") or "BLOCKED")
    ai["status"] = status
    merged["ai_review"] = ai
    for flag in flags:
        merged["warnings"].append(f"AI 风险提示：{flag}")
    recommendation = str(ai.get("recommendation") or "").strip()
    if status == "OK":
        if recommendation:
            merged["warnings"].append(f"AI 复核建议：{recommendation}")
    else:
        code = ai.get("error_code") or "MODEL_UNAVAILABLE"
        merged["warnings"].append(f"AI 复核不可用（{code}），请人工复核原图与成品")
    return merged
