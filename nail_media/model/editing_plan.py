"""第二期计划契约（EDIT2-BR-002）：纯数据校验与状态迁移规则，不读写文件/数据库。"""
from __future__ import annotations

PLAN_STATES = ("PROPOSED", "INVALID", "CONFIRMED", "FAILED")
TERMINAL_PLAN_STATES = ("CONFIRMED",)
MAX_REQUEST_TEXT = 1000

_TRANSITIONS = {
    ("PROPOSED", "PROPOSED"),
    ("PROPOSED", "CONFIRMED"),
    ("PROPOSED", "INVALID"),
    ("PROPOSED", "FAILED"),
    ("INVALID", "CONFIRMED"),
    ("FAILED", "CONFIRMED"),
}


def validate_request_text(value) -> str:
    """用户自然语言需求：去除首尾空白后 1..1000 字。"""
    if not isinstance(value, str):
        raise ValueError("request_text 必须是字符串")
    text = value.strip()
    if not text:
        raise ValueError("request_text 不能为空")
    if len(text) > MAX_REQUEST_TEXT:
        raise ValueError(f"request_text 不能超过 {MAX_REQUEST_TEXT} 字")
    return text


def can_transition(current: str, target: str) -> bool:
    if current not in PLAN_STATES or target not in PLAN_STATES:
        return False
    return (current, target) in _TRANSITIONS
