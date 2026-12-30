"""模型输出校验（EDIT2-BR-004）：JSON parse + Pydantic + 注册表 schema 双校验。

规则：
- 只接受纯 JSON 对象（拒绝 Markdown 代码围栏、数组、null）；
- 未知字段/未知工具/越界参数/错误步骤顺序一律拒绝；
- 返回规范化后的 recipe 纯 dict，绝不执行模型输出中的任何内容。
"""
from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from nail_media.model.editing_schema import RecipeError
from nail_media.service.editing import tool_registry as registry


class InvalidModelOutput(ValueError):
    def __init__(self, message: str, code: str = "INVALID_MODEL_OUTPUT"):
        super().__init__(message)
        self.code = code
        self.message = message


class _StepModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)


class _RecipeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipe_version: Literal["1.0"]
    steps: list[_StepModel] = Field(min_length=1, max_length=12)


def validate_model_output(raw_text: str, *, allowed_tools: set[str] | None = None) -> dict:
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise InvalidModelOutput("模型未返回内容")
    text = raw_text.strip()
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError) as error:
        raise InvalidModelOutput(f"模型输出不是合法 JSON：{error.msg if hasattr(error, 'msg') else error}") from None
    if not isinstance(payload, dict):
        raise InvalidModelOutput("模型输出必须是 JSON 对象")
    try:
        model = _RecipeModel.model_validate(payload)
    except ValidationError as error:
        details = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            for item in error.errors()[:4])
        raise InvalidModelOutput(f"模型输出不符合结构约束：{details}") from None
    allowed = set(allowed_tools) if allowed_tools is not None else set(registry.TOOLS)
    for index, step in enumerate(model.steps):
        if step.tool not in allowed:
            raise InvalidModelOutput(f"recipe.steps[{index}]: 未注册的工具：{step.tool}")
    recipe = model.model_dump()
    try:
        validated = registry.validate_recipe(recipe)
    except RecipeError as error:
        raise InvalidModelOutput(f"方案校验失败：{error}") from None
    return validated
