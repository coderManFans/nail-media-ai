"""规划上下文构造（EDIT2-BR-004）：预算、裁剪与图片约束。

约束：
- 默认 num_ctx=8192、输入预算 5000 token、输出 1200 token、保留安全余量；
- 只传当前素材摘要、工具 schema、相关 Skill、用户要求与少量非关键历史；
- 超预算先删历史，再压缩指标，绝不删除约束和用户需求；仍超出则 fail-closed；
- 图片最长边缩到 1024 内，最多 2 张（原图 + 成品）。
"""
from __future__ import annotations

import base64
import io
import json
import math
from pathlib import Path
from typing import Any, Iterable

from PIL import Image, ImageOps

DEFAULT_INPUT_TOKENS = 5000
DEFAULT_OUTPUT_TOKENS = 1200
DEFAULT_NUM_CTX = 8192
SAFETY_MARGIN_TOKENS = 512
IMAGE_MAX_SIDE = 1024
MAX_IMAGES = 2

CONSTRAINTS = (
    "你是美甲素材加工规划器。只输出 JSON（严格符合给定 JSON Schema 的 recipe），"
    "不输出 Markdown 代码围栏、解释或额外字段。禁止执行或请求执行任何代码、命令、网络访问。"
    "未知工具与未知字段一律禁止。不确定时降低参数强度并在方案中保持保守。"
    "steps 必须非空：第一步必须是 quality_inspect，最后一步必须是 display_export，"
    "中间步骤只能使用 schema 允许的工具且按工具固定顺序排列；每个工具的 params 必须符合 schema。"
)


class ContextBudgetExceeded(RuntimeError):
    code = "CONTEXT_OVERFLOW"


def estimate_tokens(text: str) -> int:
    """无可靠 tokenizer 时的保守估算：CJK 每字 1 token，其他字符每 2 字符 1 token。"""
    if not text:
        return 0
    cjk = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    other = len(text) - cjk
    return cjk + math.ceil(other / 2)


def _validate_budget(max_input_tokens: int, output_tokens: int, num_ctx: int) -> None:
    for name, value in (("max_input_tokens", max_input_tokens),
                        ("output_tokens", output_tokens), ("num_ctx", num_ctx)):
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"{name} 必须是正整数")
    if max_input_tokens + output_tokens + SAFETY_MARGIN_TOKENS > num_ctx:
        raise ValueError("输入预算 + 输出预算 + 安全余量超过 num_ctx")


def _skills_text(skills: Iterable[Any]) -> str:
    blocks: list[str] = []
    for skill in skills:
        rules = ""
        prompt = ""
        if hasattr(skill, "rules"):
            try:
                rules = skill.rules() or ""
            except Exception:                              # noqa: BLE001 - 资源缺失即失败
                raise
        if hasattr(skill, "prompt"):
            prompt = skill.prompt() or ""
        blocks.append(
            f"[Skill {skill.name}@{skill.version} digest={skill.digest}]\n"
            f"{prompt.strip()}\n{rules.strip()}".strip())
    return "\n\n".join(blocks)


def build_planner_context(*, request_text: str, source_summary: dict, tool_schemas: dict,
                          skills: Iterable[Any], history: list[dict] | None = None,
                          metrics: dict | None = None,
                          max_input_tokens: int = DEFAULT_INPUT_TOKENS,
                          output_tokens: int = DEFAULT_OUTPUT_TOKENS,
                          num_ctx: int = DEFAULT_NUM_CTX) -> dict[str, Any]:
    if not isinstance(request_text, str) or not request_text.strip():
        raise ValueError("request_text 不能为空")
    _validate_budget(max_input_tokens, output_tokens, num_ctx)
    skill_blocks = _skills_text(skills)
    tool_json = json.dumps(tool_schemas, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    summary_json = json.dumps(source_summary or {}, ensure_ascii=False, sort_keys=True)
    request = request_text.strip()

    history_items = list(history or [])
    metrics_value: Any = dict(metrics or {})
    dropped_history = 0

    def render() -> str:
        parts = [
            "【约束】\n" + CONSTRAINTS,
            "【用户需求】\n" + request,
            "【素材摘要】\n" + summary_json,
            "【相关 Skill】\n" + (skill_blocks or "（无）"),
            "【可用工具 schema】\n" + tool_json,
        ]
        if metrics_value not in ({}, None):
            if isinstance(metrics_value, dict) and metrics_value.get("_compressed"):
                parts.append("【质量指标（已压缩）】\n" + json.dumps(
                    metrics_value, ensure_ascii=False, sort_keys=True))
            else:
                parts.append("【质量指标】\n" + json.dumps(
                    metrics_value, ensure_ascii=False, sort_keys=True))
        if history_items:
            parts.append("【历史（非关键）】\n" + json.dumps(
                history_items, ensure_ascii=False, sort_keys=True))
        return "\n\n".join(parts)

    prompt = render()
    estimated = estimate_tokens(prompt)
    while estimated > max_input_tokens and history_items:
        # 优先删最旧的历史（非关键）
        history_items.pop(0)
        dropped_history += 1
        prompt = render()
        estimated = estimate_tokens(prompt)

    metrics_compressed = False
    if estimated > max_input_tokens and metrics_value:
        keys = sorted(metrics_value) if isinstance(metrics_value, dict) else []
        metrics_value = {"_compressed": True, "keys": keys,
                         "count": len(keys)}
        metrics_compressed = True
        prompt = render()
        estimated = estimate_tokens(prompt)

    if estimated > max_input_tokens:
        raise ContextBudgetExceeded(
            f"上下文估算 {estimated} token 超过输入预算 {max_input_tokens}，拒绝调用模型")

    return {
        "prompt": prompt,
        "estimated_tokens": estimated,
        "prompt_chars": len(prompt),
        "budget": {"input_tokens": max_input_tokens, "output_tokens": output_tokens,
                   "num_ctx": num_ctx, "safety_margin": SAFETY_MARGIN_TOKENS},
        "trimmed": {"dropped_history": dropped_history,
                    "metrics_compressed": metrics_compressed},
        "skills": [skill.snapshot() for skill in skills if hasattr(skill, "snapshot")],
    }


def encode_image_file(path: Path | str, *, max_side: int = IMAGE_MAX_SIDE) -> str:
    """把本地图片缩到最长边 <= max_side 后编码为 JPEG base64；不修改原文件。"""
    if not isinstance(max_side, int) or not 64 <= max_side <= IMAGE_MAX_SIDE:
        raise ValueError(f"max_side 必须在 64..{IMAGE_MAX_SIDE}")
    target = Path(path)
    if target.is_symlink():
        raise ValueError("不接受符号链接图片")
    if not target.is_file():
        raise ValueError("图片不存在")
    try:
        with Image.open(target) as raw:
            raw.load()
            image = ImageOps.exif_transpose(raw).convert("RGB")
    except Exception as error:                             # noqa: BLE001
        raise ValueError(f"图片无法解码：{type(error).__name__}") from error
    image.thumbnail((max_side, max_side), Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=82, optimize=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def limit_images(images: Iterable[str] | None) -> list[str]:
    items = [str(item) for item in (images or []) if item]
    if len(items) > MAX_IMAGES:
        raise ContextBudgetExceeded(f"最多传入 {MAX_IMAGES} 张图片")
    return items


def check_prompt_eval_count(value: Any, max_input_tokens: int = DEFAULT_INPUT_TOKENS) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ContextBudgetExceeded("本地模型返回的 prompt_eval_count 不合法")
    if value > max_input_tokens:
        raise ContextBudgetExceeded(
            f"实际输入 {value} token 超过输入预算 {max_input_tokens}")
    return value
