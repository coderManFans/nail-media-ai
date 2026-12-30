"""AI 质量评审（EDIT2-BR-006）：原图 vs 成品对比，只返回风险与建议，不改变审核状态。

约束：
- 只读本地 Skill（nail-editing-review）+ 本地 Ollama；模型不可用/超预算/输出非法一律
  fail-closed 为 BLOCKED 并保留人工复核路径；
- 最多传入原图 + 成品两张图（最长边 1024），预算内裁剪指标；
- 输出经 JSON schema + Pydantic 双校验，拒绝任何 review_status/approved 等审核字段；
- 最多一次 JSON 修复；不保存隐藏推理。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from nail_media.model.editing_schema import RecipeError, validate_value
from nail_media.service.editing.agent import context_builder
from nail_media.service.editing.agent.skill_loader import (
    DEFAULT_ROOT,
    SkillUnavailableError,
    load,
)
from nail_media.tool.llm import editing_provider

REVIEW_SKILL = "nail-editing-review"
MAX_ATTEMPTS = 2
MAX_REPORT_PROMPT_TOKENS = context_builder.DEFAULT_INPUT_TOKENS
SAFE_RECOMMENDATION = "AI 复核不可用，请人工对比原图与成品后决定是否批准"
SAFE_SUGGESTIONS = ["请人工对比原图与成品后决定是否批准"]

CONSTRAINTS = (
    "你是美甲素材质量复核助手。比较原图与加工成品，只输出 JSON，禁止 Markdown 与额外字段。"
    "只返回风险标记与人工复核建议；禁止自动审核、不得批准或发布，不修改审核状态。"
    "保留颜色、甲型、纹理证据，不确定时标风险，不编造结论。"
)


class _ReviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk_flags: list[str] = Field(max_length=20)
    recommendation: str = Field(min_length=1, max_length=1000)


def _blocked(code: str, message: str, *, model_id: str | None = None,
             model_digest: str | None = None, skill_digest: str | None = None,
             attempts: int = 0, risk_flag: str = "ai_review_unavailable") -> dict[str, Any]:
    return {
        "status": "BLOCKED",
        "error_code": code,
        "risk_flags": [risk_flag],
        "recommendation": SAFE_RECOMMENDATION,
        "reasons": [message],
        "suggestions": list(SAFE_SUGGESTIONS),
        "model_id": model_id,
        "model_digest": model_digest,
        "skill_digest": skill_digest,
        "attempts": attempts,
    }


def _parse_review(raw_text: str, schema: dict) -> dict:
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("模型未返回内容")
    try:
        payload = json.loads(raw_text.strip())
    except (json.JSONDecodeError, ValueError) as error:
        raise ValueError(f"模型输出不是合法 JSON：{error}") from None
    if not isinstance(payload, dict):
        raise ValueError("模型输出必须是 JSON 对象")
    try:
        validate_value(payload, schema, "review")
    except RecipeError as error:
        raise ValueError(f"模型输出不符合 Skill schema：{error}") from None
    try:
        model = _ReviewOutput.model_validate(payload)
    except ValidationError as error:
        details = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            for item in error.errors()[:4])
        raise ValueError(f"模型输出结构不合法：{details}") from None
    risk_flags = [flag.strip() for flag in model.risk_flags if flag.strip()]
    recommendation = model.recommendation.strip()
    if not recommendation:
        raise ValueError("recommendation 不能为空")
    return {"risk_flags": risk_flags, "recommendation": recommendation}


def _build_prompt(skill, metrics: dict | None, source_sha: str | None) -> str:
    prompt_head = (
        "【约束】\n" + CONSTRAINTS
        + "\n\n【Skill 规则】\n" + (skill.rules().strip() or "（无）")
        + "\n\n【Skill 提示】\n" + skill.prompt().strip()
        + "\n\n【输出要求】\n只输出 {\"risk_flags\": [\"中文风险\"], "
          "\"recommendation\": \"中文人工复核建议\"}；禁止出现 review_status/approved 字段。"
        + "\n\n【对比图片】\n第 1 张是原图，第 2 张是加工成品；请比较颜色、甲型、纹理与构图风险。"
    )
    metrics_value: Any = dict(metrics or {})
    summary = {"source_sha": source_sha} if source_sha else {}

    def render() -> str:
        parts = [prompt_head]
        if summary:
            parts.append("【素材摘要】\n" + json.dumps(summary, ensure_ascii=False, sort_keys=True))
        if metrics_value:
            parts.append("【质量指标】\n" + json.dumps(
                metrics_value, ensure_ascii=False, sort_keys=True))
        return "\n\n".join(parts)

    prompt = render()
    if context_builder.estimate_tokens(prompt) > MAX_REPORT_PROMPT_TOKENS and metrics_value:
        keys = sorted(metrics_value) if isinstance(metrics_value, dict) else []
        metrics_value = {"_compressed": True, "keys": keys[:20], "count": len(keys)}
        prompt = render().replace("【质量指标】", "【质量指标（已压缩）】")
    return prompt


class AIReviewer:
    def __init__(self, *, provider: Any = None, skills_root: Path | str = DEFAULT_ROOT):
        self.provider = provider or editing_provider.EditingProvider()
        self.skills_root = skills_root

    def review(self, *, original_path: Path | str, derivative_path: Path | str,
               metrics: dict | None = None,
               source_sha: str | None = None) -> dict[str, Any]:
        try:
            skill = load(REVIEW_SKILL, root=self.skills_root)
        except SkillUnavailableError as error:
            return _blocked("SKILL_UNAVAILABLE", f"{error.code}: {error.detail}")
        skill_schema = skill.schema()

        try:
            probe = self.provider.probe()
        except editing_provider.EditingProviderError as error:
            return _blocked("MODEL_UNAVAILABLE", error.message,
                            skill_digest=skill.digest)
        if not isinstance(probe, dict) or not probe.get("available"):
            reason = (probe or {}).get("reason") if isinstance(probe, dict) else None
            return _blocked("MODEL_UNAVAILABLE", reason or "本地模型不可用",
                            model_id=(probe or {}).get("id") if isinstance(probe, dict) else None,
                            skill_digest=skill.digest)
        model_id = str(probe.get("id") or getattr(self.provider, "model", ""))
        model_digest = str(probe.get("digest") or "")

        try:
            original_b64 = context_builder.encode_image_file(original_path)
            derivative_b64 = context_builder.encode_image_file(derivative_path)
        except ValueError as error:
            return _blocked("INVALID_IMAGE", str(error), model_id=model_id,
                            model_digest=model_digest, skill_digest=skill.digest)
        images = context_builder.limit_images([original_b64, derivative_b64])

        prompt = _build_prompt(skill, metrics, source_sha)
        attempts = 0
        last_error: str = ""
        while attempts < MAX_ATTEMPTS:
            attempts += 1
            try:
                generated = self.provider.generate(
                    prompt, images=images, schema=skill_schema, model=model_id,
                    num_ctx=context_builder.DEFAULT_NUM_CTX,
                    max_output=context_builder.DEFAULT_OUTPUT_TOKENS)
            except editing_provider.EditingProviderError as error:
                code = "TIMEOUT" if error.code == "TIMEOUT" else (
                    "INVALID_RESPONSE" if error.code == "INVALID_RESPONSE" else "MODEL_UNAVAILABLE")
                return _blocked(code, error.message, model_id=model_id,
                                model_digest=model_digest, skill_digest=skill.digest,
                                attempts=attempts - 1)
            try:
                context_builder.check_prompt_eval_count(
                    generated.get("prompt_eval_count"), MAX_REPORT_PROMPT_TOKENS)
            except context_builder.ContextBudgetExceeded as error:
                return _blocked("CONTEXT_OVERFLOW", str(error), model_id=model_id,
                                model_digest=model_digest, skill_digest=skill.digest,
                                attempts=attempts)
            try:
                parsed = _parse_review(generated.get("text", ""), skill_schema)
            except ValueError as error:
                last_error = str(error)
                if attempts < MAX_ATTEMPTS:
                    prompt += (
                        "\n\n【上次输出未通过校验】\n"
                        + f"原因：{last_error}\n"
                        + "请重新输出完整 JSON；只包含 risk_flags 与 recommendation，"
                          "禁止 review_status/approved 或任何额外字段。"
                    )
                continue
            return {
                "status": "OK",
                "risk_flags": parsed["risk_flags"],
                "recommendation": parsed["recommendation"],
                "reasons": [parsed["recommendation"]],
                "suggestions": [parsed["recommendation"]],
                "model_id": model_id,
                "model_digest": model_digest,
                "skill_digest": skill.digest,
                "attempts": attempts,
            }
        return _blocked("INVALID_MODEL_OUTPUT", last_error or "模型输出校验失败",
                        model_id=model_id, model_digest=model_digest,
                        skill_digest=skill.digest, attempts=attempts,
                        risk_flag="ai_review_invalid")
