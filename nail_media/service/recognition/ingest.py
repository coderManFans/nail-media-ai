"""V3 入库策略：把识别结果接到打标主链路上（可选，默认关闭）。

职责边界（务必保持）：
- **只负责甲型/甲长**：其他字段（颜色/款式/content_type/nail_part/证据）仍由 V2 产出，V3 不覆盖；
- 有明确结论才回写：`status='success'` 才写 `image_tags.payload` 的
  `nail_shape` / `nail_length` 两个键，其他键逐字保留；
- 没把握就只留痕：`review`/`failed` 一律不回写，等人工在「甲型甲长复核」处理；
- 每次调用都追加一条 `recognition_runs`（含失败），不 update/delete，可回滚审计（D-NR-08）；
- 人工标签（`manual_tags`）永远不动。
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import get_args

from nail_media.model.tag_schema import TagsV2
from nail_media.service.recognition.service import RecognitionService

BASE_VERSION = "v2"
# 直接从 V2 模型取枚举，避免出现两套常量（REC-BR-002 单一事实来源）
SHAPE_ENUM = set(get_args(TagsV2.model_fields["nail_shape"].annotation))
LENGTH_ENUM = set(get_args(TagsV2.model_fields["nail_length"].annotation))
# V3 只拥有这两个字段；其余字段属于 V2 的语义范围。
V3_OWNED_FIELDS = ("nail_shape", "nail_length")
APPLICABLE_STATUS = ("success", "review")


@dataclass
class RefineResult:
    applied: bool
    reason: str
    run_id: str
    status: str
    issues: list = field(default_factory=list)
    applied_fields: list = field(default_factory=list)


def base_tags(db: sqlite3.Connection, sha: str, model: str):
    """取 V2 原始标签行；不存在或状态不可用时返回 None。"""
    row = db.execute(
        "SELECT status,payload FROM image_tags WHERE image_sha=? AND model=? AND version=?",
        (sha, model, BASE_VERSION)).fetchone()
    if not row or row[0] not in APPLICABLE_STATUS:
        return None
    return json.loads(row[1])


def applies(tags: dict, sha: str = "") -> tuple[bool, str]:
    """判断 V3 结果是否允许回写（纯函数，便于测试与审计）。"""

    if tags.get("content_type") not in ("finished", "process"):
        return False, "not_nail_art"
    if tags.get("nail_part") not in ("hand", "foot", "both"):
        return False, "part_not_confident"
    if tags.get("design_visibility") != "clear":
        return False, "design_not_clear"
    return True, "ok"


def conclusive_fields(output: dict) -> list[str]:
    """逐字段决定是否可回写：未知不是更好的答案，因此未知的字段一律跳过。

    两个字段互相独立：只判出甲型时可以只写甲型，甲长保留 V2 原值。
    """
    return [field for field in V3_OWNED_FIELDS
            if output.get(field) not in (None, "", "未知")]


def write_back(db: sqlite3.Connection, sha: str, model: str, values: dict) -> list[str]:
    """把 V3 的甲型/甲长（仅传入的字段）合并进 V2 标签；其他字段与人工标签不动。

    返回实际写入的字段名列表。
    """
    if db.execute("SELECT 1 FROM manual_tags WHERE image_sha=?", (sha,)).fetchone():
        return []  # 人工已修正的素材不再自动覆盖
    row = db.execute(
        "SELECT payload FROM image_tags WHERE image_sha=? AND model=? AND version=?",
        (sha, model, BASE_VERSION)).fetchone()
    if not row:
        return []
    # 只校验我们要写的两个值是否属于 V2 枚举；V2 payload 其余字段由 V2 负责，
    # 这里不做整体重校验（历史 payload 带有溯源键，不属于本模块语义）。
    for field, value in values.items():
        if field not in V3_OWNED_FIELDS:
            raise ValueError(f"Field not owned by V3: {field}")
        allowed = SHAPE_ENUM if field == "nail_shape" else LENGTH_ENUM
        if value not in allowed:
            raise ValueError(f"Value outside V2 enums: {field}={value!r}")
    tags = json.loads(row[0])
    updated = {**tags, **values}
    with db:
        db.execute("UPDATE image_tags SET payload=?, updated_at=CURRENT_TIMESTAMP "
                   "WHERE image_sha=? AND model=? AND version=?",
                   (json.dumps(updated, ensure_ascii=False), sha, model, BASE_VERSION))
    return list(values)


def refine(service: RecognitionService, db_path: Path, sha: str, image_path: Path, *,
           model: str, content_type=None, design_visibility=None) -> RefineResult:
    """跑一次 V3，并把结论按策略落在标签上。"""
    run = service.run(sha, image_path, content_type=content_type,
                      design_visibility=design_visibility, model=model)
    if run.status != "success" or not run.output:
        # 失败/待复核：只留痕，标签保持 V2 原值，进入人工复核队列
        return RefineResult(False, "needs_review", run.run_id, run.status, list(run.issues))
    with sqlite3.connect(db_path) as db:
        tags = base_tags(db, sha, model)
        if tags is None:
            return RefineResult(False, "no_base_tags", run.run_id, run.status, [])
        allowed, reason = applies(tags)
        if not allowed:
            return RefineResult(False, reason, run.run_id, run.status, [])
        fields = conclusive_fields(run.output)
        if not fields:
            return RefineResult(False, "all_fields_unknown", run.run_id, run.status, [])
        written = write_back(db, sha, model, {field: run.output[field] for field in fields})
        if not written:
            return RefineResult(False, "manual_tags_protected", run.run_id, run.status, [])
    return RefineResult(True, "applied", run.run_id, run.status, [], written)