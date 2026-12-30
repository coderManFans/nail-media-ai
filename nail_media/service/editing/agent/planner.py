"""编辑规划 Agent（EDIT2-BR-004）：只产出 recipe，不执行工具。

流程：校验需求 → 加载相关 Skill（只读 + digest）→ 探测本地模型 digest → 构造预算内上下文
→ 结构化输出（JSON schema + Pydantic + 注册表双校验）→ 失败最多一次 JSON 修复
→ 仍失败则返回明确错误，由调用方退回手工模板。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from nail_media.model import editing_plan as plan_model
from nail_media.service.editing import tool_registry as registry
from nail_media.service.editing.agent import context_builder, plan_validator
from nail_media.service.editing.agent.skill_loader import (
    DEFAULT_ROOT,
    SKILL_NAMES,
    SkillUnavailableError,
    load,
    load_all,
    skills_digest,
)
from nail_media.tool.llm import editing_provider

SKILL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "nail-editing-smart-crop": ("裁剪", "构图", "比例", "1:1", "3:4", "9:16", "裁成", "居中"),
    "nail-editing-background": ("背景", "虚化", "抠图", "透明", "去背", "纯色"),
    "nail-editing-quality": ("清晰", "质量", "检查", "锐化", "降噪", "超分", "放大"),
    "nail-editing-review": ("审核", "保真", "风险", "对比"),
    "nail-editing-display": ("导出", "尺寸", "格式", "webp", "png", "jpeg", "展示"),
}
MAX_REPAIR_ATTEMPTS = 1


class PlannerError(RuntimeError):
    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


def select_skills(request_text: str) -> list[str]:
    """按需求关键词选择相关 Skill（planner 必选，其余按命中）。"""
    lowered = request_text.lower()
    selected = ["nail-editing-planner"]
    for name, keywords in SKILL_KEYWORDS.items():
        if any(keyword.lower() in lowered for keyword in keywords):
            selected.append(name)
    return selected


def _risk_flags(recipe: dict, source_summary: dict) -> list[str]:
    flags: list[str] = ["manual_confirmation_required"]
    tools = [step["tool"] for step in recipe.get("steps", [])]
    width = int(source_summary.get("width") or 0)
    height = int(source_summary.get("height") or 0)
    if (width and width < 512) or (height and height < 512):
        flags.append("low_resolution")
    if "super_resolution" in tools:
        flags.append("upscale_may_change_style")
    if "smart_crop" in tools:
        flags.append("smart_crop_review_required")
    if "background_remove" in tools:
        flags.append("transparent_background_review")
    return flags


class EditingPlanner:
    def __init__(self, *, provider: Any = None, skills_root: Path | str = DEFAULT_ROOT,
                 max_input_tokens: int = context_builder.DEFAULT_INPUT_TOKENS,
                 output_tokens: int = context_builder.DEFAULT_OUTPUT_TOKENS):
        self.provider = provider or editing_provider.EditingProvider()
        self.skills_root = skills_root
        self.max_input_tokens = max_input_tokens
        self.output_tokens = output_tokens

    @staticmethod
    def manual_template() -> dict:
        """模型不可用/失败时的手工模板：全部使用本地稳定可用的工具。"""
        return {
            "recipe_version": "1.0",
            "steps": [
                {"tool": "quality_inspect", "params": {}},
                {"tool": "sharpen", "params": {"amount": 0.3}},
                {"tool": "display_export", "params": {
                    "format": "webp", "quality": 85, "max_side": 1024}},
            ],
        }

    def _load_skills(self, names: list[str]):
        try:
            loaded = load_all(names=names, root=self.skills_root)
        except SkillUnavailableError as error:
            raise PlannerError("SKILL_UNAVAILABLE", f"{error.code}: {error.detail}") from None
        ordered = [loaded[name] for name in names if name in loaded]
        return ordered

    def plan(self, *, source_summary: dict, request_text: str,
             images: list[str] | None = None, history: list[dict] | None = None,
             metrics: dict | None = None,
             skill_names: list[str] | None = None) -> dict[str, Any]:
        try:
            request = plan_model.validate_request_text(request_text)
        except ValueError as error:
            raise PlannerError("INVALID_PARAMS", str(error)) from None
        names = list(skill_names) if skill_names is not None else select_skills(request)
        if "nail-editing-planner" not in names:
            names.insert(0, "nail-editing-planner")
        skills = self._load_skills(names)
        try:
            digest = skills_digest(skills)
        except SkillUnavailableError as error:
            raise PlannerError("SKILL_UNAVAILABLE", str(error)) from None

        probe = self.provider.probe()
        if not isinstance(probe, dict) or not probe.get("available"):
            reason = (probe or {}).get("reason") if isinstance(probe, dict) else None
            detail = (probe or {}).get("code") if isinstance(probe, dict) else None
            raise PlannerError("MODEL_UNAVAILABLE", reason or detail or "本地模型不可用")
        model_id = str(probe.get("id") or getattr(self.provider, "model", ""))
        model_digest = str(probe.get("digest") or "")

        try:
            encoded_images = context_builder.limit_images(images)
            context = context_builder.build_planner_context(
                request_text=request, source_summary=source_summary,
                tool_schemas=registry.recipe_schema(), skills=skills,
                history=history, metrics=metrics,
                max_input_tokens=self.max_input_tokens,
                output_tokens=self.output_tokens,
            )
        except context_builder.ContextBudgetExceeded as error:
            raise PlannerError("CONTEXT_OVERFLOW", str(error)) from None

        schema = registry.recipe_schema()
        prompt = context["prompt"]
        attempts = 0
        last_error: plan_validator.InvalidModelOutput | None = None
        recipe: dict | None = None
        metrics_out: dict[str, Any] = {}
        while attempts <= MAX_REPAIR_ATTEMPTS:
            attempts += 1
            try:
                generated = self.provider.generate(
                    prompt, images=encoded_images, schema=schema, model=model_id,
                    num_ctx=context_builder.DEFAULT_NUM_CTX,
                    max_output=self.output_tokens)
            except editing_provider.EditingProviderError as error:
                code = "TIMEOUT" if error.code == "TIMEOUT" else (
                    "INVALID_RESPONSE" if error.code in ("INVALID_RESPONSE", "OLLAMA_HTTP_ERROR")
                    else "MODEL_UNAVAILABLE")
                raise PlannerError(code, error.message, retryable=error.code in (
                    "TIMEOUT", "OLLAMA_UNREACHABLE")) from None
            try:
                context_builder.check_prompt_eval_count(
                    generated.get("prompt_eval_count"), self.max_input_tokens)
            except context_builder.ContextBudgetExceeded as error:
                raise PlannerError("CONTEXT_OVERFLOW", str(error)) from None
            metrics_out = {
                "prompt_eval_count": generated.get("prompt_eval_count"),
                "eval_count": generated.get("eval_count"),
            }
            try:
                recipe = plan_validator.validate_model_output(generated.get("text", ""))
                break
            except plan_validator.InvalidModelOutput as error:
                last_error = error
                if attempts > MAX_REPAIR_ATTEMPTS:
                    break
                prompt = (
                    prompt
                    + "\n\n【上次输出未通过校验】\n"
                    + f"原因：{error.message}\n"
                    + "请重新生成完整 JSON；只输出符合工具 schema 的 recipe，"
                      "禁止 Markdown、禁止未知字段和未知工具。"
                )
        if recipe is None:
            detail = last_error.message if last_error else "模型输出校验失败"
            raise PlannerError("INVALID_MODEL_OUTPUT", detail)

        risk_flags = _risk_flags(recipe, source_summary)
        summary_text = f"已生成 {len(recipe['steps'])} 步加工方案，待人工确认后由任务执行"
        outcome = {
            "recipe": recipe,
            "risk_flags": risk_flags,
            "model_id": model_id,
            "model_digest": model_digest,
            "skill_digest": digest,
            "skills": [skill.snapshot() for skill in skills],
            "attempts": attempts,
            "summary": summary_text,
            "metrics": metrics_out,
            "context_patch": {
                "planner_summary": summary_text,
                "source_summary": dict(source_summary or {}),
                "tool_ids": [skill.name for skill in skills],
                "skills": [skill.snapshot() for skill in skills],
                "attempts": attempts,
                "provider_metrics": metrics_out,
                "risk_flags": risk_flags,
                "context_tokens": context["estimated_tokens"],
                "trimmed": context["trimmed"],
            },
        }
        return outcome


__all__ = ["EditingPlanner", "PlannerError", "select_skills", "SKILL_NAMES", "load"]
