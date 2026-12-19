from typing import Literal
import re
from pydantic import BaseModel, ConfigDict, Field

def part_evidence_conflict(part, evidence):
    # Conservative positive anatomy cues; ignore clauses with explicit negation.
    clauses=re.split(r"[，。；,.!;]",evidence.lower())
    positive=" ".join(c for c in clauses if not re.search(r"没有|未见|不是|并非|不确定|no |not |without ",c))
    hand=bool(re.search(r"手指|手掌|双手|两只手|一只手|手部美甲|\b(?:fingers?|fingernails?|palms?)\b",positive))
    foot=bool(re.search(r"脚趾|足趾|脚掌|足底|双脚|两只脚|足部美甲|\b(?:toes?|toenails?|feet)\b",positive))
    return (part=="foot" and hand and not foot) or (part=="hand" and foot and not hand)

class Tags(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    is_nail_art: bool
    image_quality: Literal["high","medium","low","unknown"]
    colors: list[Literal["裸粉色","奶白色","酒红色","奶茶色","雾霾蓝","抹茶绿","焦糖棕","黑色","白色","红色","粉色","蓝色","绿色","紫色","黄色","橙色","灰色","金色","银色","透明","其他"]] = Field(max_length=8)
    styles: list[Literal["法式","猫眼","渐变","晕染","镜面","纯色","珍珠","碎钻","蝴蝶结","立体花朵","其他"]] = Field(max_length=6)
    nail_shape: Literal["短圆甲","圆甲","杏仁甲","方甲","方圆甲","尖甲","棺材甲","未知"]
    nail_length: Literal["短甲","中长甲","长甲","未知"]
    decorations: list[Literal["珍珠","碎钻","蝴蝶结","花朵","亮片","金属","贴纸","其他"]] = Field(max_length=8)
    finish: list[Literal["亮面","哑光","珠光","镜面","其他"]] = Field(max_length=4)
    scenes: list[Literal["通勤","约会","婚礼","度假","聚会","日常"]] = Field(max_length=3)
    seasons: list[Literal["春季","夏季","秋季","冬季"]] = Field(max_length=4)
    visual_evidence: str = Field(max_length=500)
    inference_evidence: str = Field(max_length=500)
    description: str = Field(max_length=500)
    confidence: float = Field(ge=0,le=1)
    inference_confidence: float = Field(ge=0,le=1)

    def result(self):
        data = self.model_dump()
        if not self.is_nail_art:
            for key in ("colors","styles","decorations","finish","scenes","seasons"):
                data[key] = []
            data["nail_shape"] = data["nail_length"] = "未知"
        for key in ("colors","styles","decorations","finish","scenes","seasons"):
            data[key] = list(dict.fromkeys(data[key]))
        data["need_review"] = (not self.is_nail_art or self.confidence < 0.75
                               or self.image_quality in ("low","unknown")
                               or bool(data["scenes"] or data["seasons"]) and self.inference_confidence < 0.65)
        return data


class TagsV2(Tags):
    content_type: Literal["finished","process","product","unrelated","unknown"]
    nail_part: Literal["hand","foot","both","unknown"]
    design_visibility: Literal["clear","partial","none","unknown"]
    style_evidence: dict[str, str] = Field(max_length=6)

    def result(self):
        data = super().result()
        issues = []
        if self.content_type in ('finished','process'):
            evidence = self.description + ' ' + self.visual_evidence
            if part_evidence_conflict(self.nail_part,evidence):
                issues.append('nail_part_evidence_conflict')
                # 证据与结论互相矛盾时不保留错误部位，降级为未知进入复核
                data['nail_part'] = 'unknown'
            if self.nail_part == 'unknown':
                issues.append('nail_part_unknown')
        if self.is_nail_art != (self.content_type in ("finished","process")) and self.content_type != "unknown":
            issues.append("content_type_conflict")
        if self.content_type == "finished" and self.design_visibility != "clear":
            issues.append("finished_design_not_clear")
        if self.content_type == "finished" and not self.colors:
            issues.append("missing_color")
        for style in data["styles"]:
            if not self.style_evidence.get(style,"").strip():
                issues.append("missing_style_evidence:" + style)
        if "纯色" in data["styles"] and set(data["styles"]) & {"渐变","晕染","法式"}:
            issues.append("potential_style_conflict")
        if {"亮面","哑光"} <= set(data["finish"]):
            issues.append("mixed_finish_review")
        if self.content_type != "finished" or self.design_visibility != "clear":
            for key in ("colors","styles","decorations","finish"):
                data[key] = []
            data["nail_shape"] = data["nail_length"] = "未知"
            data["style_evidence"] = {}
        else:
            data["style_evidence"] = {k:v for k,v in self.style_evidence.items() if k in data["styles"]}
        data["scenes"] = []
        data["seasons"] = []
        data["inference_evidence"] = ""
        data["inference_confidence"] = 0.0
        data["review_reasons"] = issues
        data["need_review"] = bool(issues or self.content_type == "unknown" or self.confidence < 0.75 or self.image_quality in ("low","unknown"))
        data["recommendation_eligible"] = bool(self.is_nail_art and self.content_type == "finished" and self.design_visibility == "clear" and not data["need_review"])
        return data
