"""编辑域的数据契约（EDIT1-BR-003）。

纯数据与校验：不导入 PIL/OpenCV、不读写文件，保证 schema 可以被任意层复用。
工具注册表（service/editing/tool_registry.py）从各工具的 params_schema 生成
recipe schema，与 contracts/recipe.schema.json 同源。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

RECIPE_VERSION = "1.0"
MAX_RECIPE_STEPS = 12
MAX_INPUT_BYTES = 20 * 1024 * 1024          # 单张输入上限 20MB
MAX_INPUT_PIXELS = 40_000_000               # 4000 万像素
MAX_OUTPUT_SIDE = 4096                      # 输出单边上限
MAX_OUTPUT_PIXELS = 16_000_000              # 输出 1600 万像素
EXPORT_TOOL = "display_export"
INSPECT_TOOL = "quality_inspect"
SUPER_RESOLUTION_TOOL = "super_resolution"
WATERMARK_TOOL = "watermark_removal"
TEXT_REMOVAL_TOOL = "text_removal"
BACKGROUND_BLUR_TOOL = "background_blur"
SMART_CROP_TOOL = "smart_crop"
BACKGROUND_REMOVE_TOOL = "background_remove"

# 契约错误码（contracts/tools.md）。可选依赖/模型缺失统一归入 MODEL_UNAVAILABLE。
ERROR_CODES = (
    "INVALID_PARAMS",
    "INPUT_MISSING",
    "INPUT_CHANGED",
    "RESOURCE_BUSY",
    "MODEL_UNAVAILABLE",
    "TIMEOUT",
    "CANCELLED",
    "QUALITY_FAILED",
    "IO_ERROR",
)

TOOL_STATUSES = ("SUCCEEDED", "SKIPPED", "FAILED")
RESOURCE_CLASSES = ("cpu", "ai")

MIME_BY_FORMAT = {"webp": "image/webp", "png": "image/png", "jpeg": "image/jpeg"}
EXT_BY_FORMAT = {"webp": "webp", "png": "png", "jpeg": "jpg"}


class RecipeError(ValueError):
    """方案不满足契约。"""


@dataclass(frozen=True)
class ImageArtifact:
    """一步的输出/下一步的输入。路径一律相对素材库根目录。"""

    relative_path: str
    sha256: str
    width: int
    height: int
    mime: str
    pixels: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "pixels", self.width * self.height)

    def as_dict(self) -> dict[str, Any]:
        return {
            "relative_path": self.relative_path,
            "sha256": self.sha256,
            "width": self.width,
            "height": self.height,
            "mime": self.mime,
            "pixels": self.pixels,
        }


@dataclass(frozen=True)
class ToolResult:
    status: str
    artifact: ImageArtifact | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    error_code: str | None = None
    message: str | None = None

    def __post_init__(self) -> None:
        if self.status not in TOOL_STATUSES:
            raise ValueError(f"未知工具状态：{self.status}")
        if self.error_code is not None and self.error_code not in ERROR_CODES:
            raise ValueError(f"未知错误码：{self.error_code}")
        if self.status == "FAILED" and self.error_code is None:
            raise ValueError("FAILED 必须带 error_code")
        if self.status != "FAILED" and self.error_code is not None:
            raise ValueError("非 FAILED 不应带 error_code")

    @property
    def ok(self) -> bool:
        return self.status != "FAILED"

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "artifact": self.artifact.as_dict() if self.artifact else None,
            "metrics": dict(self.metrics),
            "warnings": list(self.warnings),
            "error_code": self.error_code,
            "message": self.message,
        }


@dataclass(frozen=True)
class ToolSpec:
    id: str
    version: str
    params_schema: Mapping[str, Any]
    resource_class: str
    timeout_seconds: int

    def __post_init__(self) -> None:
        if self.resource_class not in RESOURCE_CLASSES:
            raise ValueError(f"未知资源类：{self.resource_class}")
        if not isinstance(self.params_schema, Mapping):
            raise ValueError("params_schema 必须是对象 schema")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds 必须为正")

    def as_dict(self, *, available: bool = True, reason: str | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "version": self.version,
            "resource_class": self.resource_class,
            "timeout_seconds": self.timeout_seconds,
            "available": available,
        }
        if reason:
            out["reason"] = reason
        return out

    def recipe_step_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["tool", "params"],
            "properties": {"tool": {"const": self.id}, "params": dict(self.params_schema)},
        }


# --- 受支持的 JSON Schema 子集 -----------------------------------------------
# 只覆盖 recipe.schema.json 实际用到的关键字；遇到别的关键字直接报错，避免"看着过了其实没校验"。

_TYPE_CHECKS = {
    "object": lambda value: isinstance(value, Mapping),
    "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
}


def validate_value(value: Any, schema: Mapping[str, Any], where: str) -> None:
    """校验一个值是否满足 schema；不满足抛 RecipeError。"""
    unknown = set(schema) - {
        "type", "properties", "required", "additionalProperties", "minimum", "maximum",
        "enum", "const", "minItems", "maxItems", "items", "oneOf", "description", "title",
    }
    if unknown:
        raise RecipeError(f"{where}: 不支持的 schema 关键字 {sorted(unknown)}")

    if "const" in schema and value != schema["const"]:
        raise RecipeError(f"{where}: 必须为 {schema['const']!r}，实际 {value!r}")
    if "enum" in schema and value not in schema["enum"]:
        raise RecipeError(f"{where}: 取值必须是 {schema['enum']} 之一，实际 {value!r}")
    expected = schema.get("type")
    if expected is not None:
        checks = expected if isinstance(expected, list) else [expected]
        for name in checks:
            if name not in _TYPE_CHECKS:
                raise RecipeError(f"{where}: 不支持的 type {name}")
        if not any(_TYPE_CHECKS[name](value) for name in checks):
            raise RecipeError(f"{where}: 类型应为 {expected}，实际 {type(value).__name__}")
        # bool 不是数值：integer/number 下都拒绝 True/False
        if isinstance(value, bool) and any(name in ("integer", "number") for name in checks):
            raise RecipeError(f"{where}: 必须是数值，实际布尔值")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise RecipeError(f"{where}: 不得小于 {schema['minimum']}，实际 {value}")
        if "maximum" in schema and value > schema["maximum"]:
            raise RecipeError(f"{where}: 不得大于 {schema['maximum']}，实际 {value}")

    if isinstance(value, Mapping):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                raise RecipeError(f"{where}.{name}: 必填字段缺失")
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value) - set(properties))
            if extra:
                raise RecipeError(f"{where}: 不允许的字段 {extra}")
        for name, subschema in properties.items():
            if name in value:
                validate_value(value[name], subschema, f"{where}.{name}")

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise RecipeError(f"{where}: 至少 {schema['minItems']} 项，实际 {len(value)}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise RecipeError(f"{where}: 最多 {schema['maxItems']} 项，实际 {len(value)}")
        if "items" in schema:
            for index, item in enumerate(value):
                validate_value(item, schema["items"], f"{where}[{index}]")

    if "oneOf" in schema:
        matched = 0
        first_errors: list[str] = []
        for option in schema["oneOf"]:
            try:
                validate_value(value, option, where)
                matched += 1
            except RecipeError as error:
                first_errors.append(str(error))
                continue
        if matched != 1:
            # 已经能确定是哪个工具（tool 常量命中唯一分支）时，报该分支的具体参数错误
            precise = _precise_branch_error(value, schema["oneOf"], where)
            if precise is not None:
                raise precise
            raise RecipeError(f"{where}: 必须恰好匹配一种工具定义，实际匹配 {matched} 种")


def _precise_branch_error(value: Any, options: Sequence[Mapping[str, Any]],
                          where: str) -> RecipeError | None:
    """value 是带 tool 字段的步骤对象时，用命中同一 tool 的分支再校验一次以给出精确消息。"""
    if not isinstance(value, Mapping):
        return None
    tool = value.get("tool")
    candidates = [option for option in options
                  if option.get("properties", {}).get("tool", {}).get("const") == tool]
    if len(candidates) != 1:
        return None
    try:
        validate_value(value, candidates[0], where)
    except RecipeError as error:
        return RecipeError(str(error))
    return None


def build_recipe_schema(specs: Sequence[ToolSpec]) -> dict[str, Any]:
    """由工具注册表生成 recipe schema，保证 schema 与注册工具同源。"""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["recipe_version", "steps"],
        "properties": {
            "recipe_version": {"const": RECIPE_VERSION},
            "steps": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_RECIPE_STEPS,
                "items": {"oneOf": [spec.recipe_step_schema() for spec in specs]},
            },
        },
    }


def validate_recipe(recipe: Any, specs: Sequence[ToolSpec]) -> dict[str, Any]:
    """校验方案结构 + 顺序约束，返回规范化后的方案（新 dict）。"""
    validate_value(recipe, build_recipe_schema(specs), "recipe")
    steps = list(recipe["steps"])
    tools = [step["tool"] for step in steps]

    if tools[0] != INSPECT_TOOL:
        raise RecipeError(f"recipe.steps[0]: 首步必须是 {INSPECT_TOOL}，实际 {tools[0]}")
    if tools[-1] != EXPORT_TOOL:
        raise RecipeError(f"recipe.steps: 最后一步必须是 {EXPORT_TOOL}，实际 {tools[-1]}")
    if tools.count(EXPORT_TOOL) != 1:
        raise RecipeError(f"recipe.steps: {EXPORT_TOOL} 只允许出现一次，实际 {tools.count(EXPORT_TOOL)} 次")
    if tools.count(SUPER_RESOLUTION_TOOL) > 1:
        raise RecipeError(f"recipe.steps: {SUPER_RESOLUTION_TOOL} 最多一次，实际 {tools.count(SUPER_RESOLUTION_TOOL)} 次")
    for single_tool in (WATERMARK_TOOL, TEXT_REMOVAL_TOOL, BACKGROUND_BLUR_TOOL,
                        SMART_CROP_TOOL, BACKGROUND_REMOVE_TOOL):
        if tools.count(single_tool) > 1:
            raise RecipeError(f"recipe.steps: {single_tool} 最多一次，实际 {tools.count(single_tool)} 次")
    if BACKGROUND_REMOVE_TOOL in tools:
        for step in steps:
            if step["tool"] == EXPORT_TOOL and str(step["params"].get("format")) == "jpeg":
                raise RecipeError(
                    "recipe.steps: background_remove 输出透明背景，display_export 不能使用 jpeg，请改用 png 或 webp")
    if INSPECT_TOOL in tools[1:]:
        raise RecipeError(f"recipe.steps: {INSPECT_TOOL} 只允许作为首步")
    return {
        "recipe_version": RECIPE_VERSION,
        "steps": [{"tool": step["tool"], "params": dict(step["params"])} for step in steps],
    }


def validate_params(tool_id: str, params: Any, params_schema: Mapping[str, Any]) -> dict[str, Any]:
    """校验单步参数；不满足抛 RecipeError。"""
    validate_value(params, params_schema, f"{tool_id}.params")
    return dict(params)
