"""HTTP 请求体模型（对外契约，字段顺序与约束不可随意变更）。"""
from pydantic import BaseModel, Field
from typing import Literal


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
    authorized: bool = False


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
    limit: int = Field(default=10,ge=1,le=20)
    interval_hours: int = Field(default=24,ge=1,le=8760)
    enabled: bool = True
    scheduled: bool = False
    postprocess: list[Literal['frames','cluster','primary_tags','recommendation','index']] = Field(default_factory=list, max_length=5)