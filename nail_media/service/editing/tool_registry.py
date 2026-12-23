"""工具注册表：schema 与工具同源，参数校验、可用性探测与受控执行（EDIT1-BR-003）。"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from nail_media.model import editing_schema as schema
from nail_media.model.editing_schema import (
    ERROR_CODES,
    ImageArtifact,
    RecipeError,
    ToolResult,
    ToolSpec,
    validate_params,
    validate_recipe as _validate_recipe,
)
from nail_media.tool.media.editing import crop, denoise, export, inspect as inspect_tool, resize, sharpen
from nail_media.tool.media.editing.common import ToolContext, ToolFailure, cleanup_tmp, image_sha

Handler = Callable[[ToolContext, ImageArtifact, Mapping[str, Any]], ToolResult]
Availability = Callable[[], "tuple[bool, str | None]"]

# 超分（E04 接入真实 adapter）。第一期即使注册了也必须拒绝，不能用 bicubic 冒充。
SUPER_RESOLUTION_SPEC = ToolSpec(
    id="super_resolution",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {"scale": {"enum": [2, 4]}},
        "required": ["scale"],
    },
    resource_class="ai",
    timeout_seconds=180,
)


@dataclass(frozen=True)
class ToolEntry:
    spec: ToolSpec
    handler: Handler
    availability: Availability

    def status(self) -> tuple[bool, str | None]:
        return self.availability()


def _super_resolution_unavailable() -> tuple[bool, str | None]:
    return False, "超分模型未接入（E04）；不使用 bicubic 冒充"


def _super_resolution_handler(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]):
    raise ToolFailure("MODEL_UNAVAILABLE", _super_resolution_unavailable()[1] or "超分模型未接入")


def _available() -> tuple[bool, str | None]:
    return True, None


# 顺序与 contracts/recipe.schema.json 的 oneOf 一致。
_ENTRIES: tuple[ToolEntry, ...] = (
    ToolEntry(inspect_tool.SPEC, inspect_tool.execute, inspect_tool.available),
    ToolEntry(crop.SPEC, crop.execute, crop.available),
    ToolEntry(resize.SPEC, resize.execute, resize.available),
    ToolEntry(sharpen.SPEC, sharpen.execute, sharpen.available),
    ToolEntry(denoise.SPEC, denoise.execute, denoise.available),
    ToolEntry(SUPER_RESOLUTION_SPEC, _super_resolution_handler, _super_resolution_unavailable),
    ToolEntry(export.SPEC, export.execute, export.available),
)

TOOLS: Mapping[str, ToolEntry] = {entry.spec.id: entry for entry in _ENTRIES}


def specs() -> tuple[ToolSpec, ...]:
    return tuple(entry.spec for entry in _ENTRIES)


def recipe_schema() -> dict[str, Any]:
    """由注册表生成的 recipe schema（与 contracts/recipe.schema.json 同源）。"""
    return schema.build_recipe_schema(specs())


def capabilities() -> list[dict[str, Any]]:
    out = []
    for entry in _ENTRIES:
        ok, reason = entry.status()
        out.append(entry.spec.as_dict(available=ok, reason=reason))
    return out


def tool_versions() -> dict[str, str]:
    """工具版本快照：进入 execution_key，版本变化使缓存失效。"""
    return {entry.spec.id: entry.spec.version for entry in _ENTRIES}


def validate_recipe(recipe: Any) -> dict[str, Any]:
    return _validate_recipe(recipe, specs())


def _failed(code: str, message: str) -> ToolResult:
    if code not in ERROR_CODES:                            # pragma: no cover - 防御
        code = "IO_ERROR"
    return ToolResult(status="FAILED", error_code=code, message=message)


def _check_input(ctx: ToolContext, artifact: ImageArtifact) -> Path:
    path = ctx.resolve(artifact.relative_path)
    if not path.is_file():
        raise ToolFailure("INPUT_MISSING", f"输入文件不存在：{artifact.relative_path}")
    size = path.stat().st_size
    if size > schema.MAX_INPUT_BYTES:
        raise ToolFailure(
            "INVALID_PARAMS",
            f"输入 {size} 字节超过 {schema.MAX_INPUT_BYTES} 字节上限",
        )
    if image_sha(path) != artifact.sha256:
        raise ToolFailure("INPUT_CHANGED", "输入文件 SHA 与登记值不一致")
    return path


def execute(
    tool_id: str,
    ctx: ToolContext,
    artifact: ImageArtifact,
    params: Mapping[str, Any] | None = None,
) -> ToolResult:
    """执行一步：参数校验 → 可用性 → 输入核验 → 执行 → 取消/超时复核。"""
    entry = TOOLS.get(tool_id)
    if entry is None:
        return _failed("INVALID_PARAMS", f"未注册的工具：{tool_id}")
    try:
        clean_params = validate_params(tool_id, dict(params or {}), entry.spec.params_schema)
    except RecipeError as error:
        return _failed("INVALID_PARAMS", str(error))

    ok, reason = entry.status()
    if not ok:
        return _failed("MODEL_UNAVAILABLE", reason or "工具不可用")

    work_dir = ctx.work_dir if ctx.work_dir.is_absolute() else ctx.root / ctx.work_dir
    before = {p.name for p in work_dir.glob("*")} if work_dir.is_dir() else set()

    def rollback() -> None:
        """失败/超时/取消：清理本步骤新写的文件与 .tmp 半成品。"""
        cleanup_tmp(work_dir)
        if work_dir.is_dir():
            for path in work_dir.glob("*"):
                if path.name not in before and path.is_file():
                    path.unlink(missing_ok=True)

    try:
        ctx.check()
        _check_input(ctx, artifact)
        deadline = time.monotonic() + entry.spec.timeout_seconds
        effective = ctx if ctx.deadline is None else ToolContext(
            root=ctx.root,
            work_dir=ctx.work_dir,
            step_no=ctx.step_no,
            deadline=min(ctx.deadline, deadline),
            cancel=ctx.cancel,
            model_adapter=ctx.model_adapter,
        )
        result = entry.handler(effective, artifact, clean_params)
        # 取消/超时复核：超时后清理本步骤留下的产物与 .tmp
        ctx.check()
    except ToolFailure as failure:
        rollback()
        return failure.as_result()
    except OSError as error:
        rollback()
        return _failed("IO_ERROR", f"文件读写失败：{error}")
    except Exception as error:                             # noqa: BLE001 - 不静默：转为契约错误码
        rollback()
        return _failed("IO_ERROR", f"工具异常：{type(error).__name__}: {error}")
    return result
