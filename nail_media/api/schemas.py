"""HTTP 请求体模型（对外契约，字段顺序与约束不可随意变更）。"""
from pydantic import BaseModel, ConfigDict, Field
from typing import Any, Literal


class DictionaryEdit(BaseModel):
    category: Literal['colors','styles','nail_shape']
    code: str = Field(min_length=1,max_length=80)
    label: str = Field(default='',max_length=80)
    enabled: bool = True
    operation: Literal['create','update','delete'] = 'update'


class JobInput(BaseModel):
    kind: Literal['index','tags','review','recommend','pipeline','resume','collection','nail_part_review']
    limit: int = Field(default=10,ge=1,le=100)
    authorized: bool = False
    task_id: str | None = None
    retry_failed: bool = False
    scope: Literal['anomaly','foot','all','selected'] = 'anomaly'
    force: bool = False
    full: bool = False
    review_model: Literal['qwen2.5vl:7b','qwen3.5:9b'] | None = None
    image_sha: str | None = Field(default=None,pattern=r'^[a-f0-9]{64}$')


class SchedulerStart(BaseModel):
    """调度启动不再需要"授权确认"，改为按平台登录态校验（见 collection/sessions.py）。"""


class CollectionEdit(BaseModel):
    id: str
    keyword: str = Field(max_length=200)
    limit: int = Field(ge=1,le=20)
    interval_hours: int = Field(ge=1,le=8760)
    enabled: bool


class CollectionTask(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    platform: Literal['baidu','xiaohongshu','douyin','tiktok']
    keyword: str = Field(default='',max_length=200)
    input: str = Field(default='',max_length=1000)
    # 实时采集：小红书笔记 / 抖音作品链接或 ID；非空即表示 mode=detail（实时），
    # 与"本地导入目录"互斥，避免把两条完全不同的采集路径混在一个字段里。
    specified_ids: list[str] = Field(default_factory=list, max_length=20)
    limit: int = Field(default=10,ge=1,le=20)
    interval_hours: int = Field(default=24,ge=1,le=8760)
    enabled: bool = True
    scheduled: bool = False
    # None = 按平台默认：社交平台显示浏览器（CDP 真浏览器反检测更好），
    # False = 强制静默，True = 强制显示。
    show_browser: bool | None = None
    # 翻页间隔（秒）：手动执行时放慢节奏能显著降低风控概率
    sleep_seconds: float = Field(default=6, ge=1, le=60)
    # 同平台两次采集的最小间隔（分钟）：0 表示本次豁免，用于排查问题
    cooldown_minutes: int = Field(default=15, ge=0, le=240)
    # 默认勾选"抽帧 + 聚类 + AI 标签"：抖音/小红书的关键词发现会下载视频，
    # 不抽帧就没有可打标的图片；一次到位，用户不必再手动补。
    postprocess: list[Literal['frames','cluster','primary_tags','recommendation','index']] = Field(
        default_factory=lambda: ['frames', 'cluster', 'primary_tags'], max_length=5)

# --- 素材加工（CHG-20261223-001 / EDIT1-BR-006）------------------------------
# 契约要求"未知字段拒绝"：所有加工请求体都 extra="forbid"。

class EditingRecipeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    recipe: dict[str, Any]


class EditingTaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_shas: list[str] = Field(min_length=1, max_length=100)
    recipe_id: str = Field(min_length=1, max_length=64)
    request_key: str = Field(min_length=1, max_length=200)
    parent_id: str | None = Field(default=None, max_length=64)
    force: bool = False


class EditingRetryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_key: str = Field(min_length=1, max_length=200)


class EditingCancelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EditingReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVED", "REJECTED"]
    reason: str | None = Field(default=None, max_length=500)


class EditingPublishInput(BaseModel):
    """发布预演/真实提交（EDIT1-BR-007）。"""

    model_config = ConfigDict(extra="forbid")

    work_id: str = Field(min_length=1, max_length=128)
    slot: int = Field(ge=0, le=63)
    dry_run: bool = True
    confirm_authorized: bool = False
    expected_manifest_sha: str | None = Field(default=None, max_length=128)


class EditingRollbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run: bool = True
    confirm_authorized: bool = False
    expected_manifest_sha: str | None = Field(default=None, max_length=128)


class EditingPlanInput(BaseModel):
    """第二期自然语言计划（EDIT2-BR-007）。"""

    model_config = ConfigDict(extra="forbid")

    source_sha: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_text: str = Field(min_length=1, max_length=1000)
    parent_id: str | None = Field(default=None, max_length=64)


class EditingPlanConfirmInput(BaseModel):
    """确认/编辑方案并创建任务（人工确认后才入队）。"""

    model_config = ConfigDict(extra="forbid")

    recipe: dict[str, Any]
    request_key: str = Field(min_length=1, max_length=200)
