from typing import Literal
import re
from pydantic import BaseModel, ConfigDict, Field, field_validator

#: 单条款式依据的最大长度：证据是给人看的说明，过长只截断，不因此判整条标签无效。
EVIDENCE_LIMIT = 200

HAND_CUES = r"手指|指关节|手掌|手心|手背|双手|两只手|一只手|单手|手部美甲|指甲盖|\b(?:fingers?|fingernails?|palms?|fingertips?|knuckles?)\b"
FOOT_CUES = r"脚趾|足趾|脚掌|脚底|脚背|脚跟|双脚|两只脚|一只脚|脚部美甲|足部美甲|脚趾甲|\b(?:toes?|toenails?|feet|foot|soles?|heels?)\b"


def part_cues(evidence):
    """只看正面解剖描述；带否定的分句不计入。"""
    clauses = re.split(r"[，。；,.!;]", str(evidence or "").lower())
    positive = " ".join(c for c in clauses if not re.search(r"没有|未见|不是|并非|不确定|no |not |without ", c))
    return (bool(re.search(HAND_CUES, positive)), bool(re.search(FOOT_CUES, positive)))


def part_evidence_conflict(part, evidence):
    return resolve_part(part, evidence)[1]


def resolve_part(part, evidence):
    """结论与自身视觉证据矛盾时按解剖证据纠正。

    手部素材远多于足部，因此：证据只有手部线索时判 hand（含单指特写），
    只有足部线索时判 foot；返回 (纠正后的部位, 是否发生过纠正)。
    """
    hand, foot = part_cues(evidence)
    if part == "foot" and hand and not foot:
        return "hand", True
    if part == "hand" and foot and not hand:
        return "foot", True
    if part in ("unknown", "") and hand and not foot:
        return "hand", True
    return part, False

# 制作过程线索：只在明确出现操作动作/工具使用/步骤说明时纠正 finished，
# 且纠正后进入复核队列（need_review=true），不提升推荐资格。
PROCESS_CUES = (
    r"正在(?:涂抹|涂|刷|画|打磨|修|贴|粘|照灯|烤灯|制作|上色|操作|建构|封层|吸|点|推)",
    r"涂抹|刷涂|涂刷|刷上|涂上|刷一层|涂一层|涂匀|沾取|蘸取|上封层|涂封层|刷封层|上色中|制作过程|施工中|操作中",
    r"照灯|照干|烤灯|固化灯|美甲灯|紫外线灯|UV灯|打磨机|死皮剪|钢推|甲油胶瓶|胶瓶|刷头|刷子|容器内",
    r"手拿|手持|握着|另一只手|第二只手|一只手.{0,6}(?:拿|握)",
    r"(?:拿着|握着).{0,10}(?:工具|瓶|刷|笔|磁铁|灯|杯|容器)",
    r"(?:工具|瓶|容器).{0,8}(?:靠近|接触|紧贴)",
    r"未完成|半成品|未涂匀|未覆盖|刚涂到一半|未干透|未完全干燥",
    r"玻璃瓶|玻璃杯|瓶罐|容器|工具|磁铁|刷子|刷头|照灯|打磨机|指甲油瓶|甲油胶瓶|胶瓶|瓶盖?|滴管",
    r"这里.{0,10}(?:需要|要|先|再)",
    r"(?:接下来|然后|接着|首先|最后).{0,14}(?:涂|刷|照|贴|磨|剪|推|吸|点|画|封|包)",
    r"第[一二三四五六七八九十\d]+步|左右扫|扫一扫|吸一个|推出渐变",
    r"教程|速通|划重点|手把手|教你|教学|学会|轻松搞定|步骤",
    r"第[一二三四五六七八九十\d]+步",
    r"(?:步骤|第[一二三四五六七八九十\d]+步).{0,8}(?:涂|刷|照|封|底胶|贴)",
)
_NEGATION = re.compile(r"没有|未见|不是|并非|无(?:工具|刷|瓶|容器|操作|动作)|not |without ")


def process_cues(evidence):
    """只看肯定分句；带否定的分句（如“没有工具”）不计入制作过程线索。"""
    clauses = re.split(r"[，。；,.!;！？?\n]", str(evidence or ""))
    positive = " ".join(c for c in clauses if not _NEGATION.search(c))
    return any(re.search(pattern, positive) for pattern in PROCESS_CUES)




def fill_missing_style_evidence(data):
    """模型漏填 style_evidence 时用描述/视觉依据补全，避免重跑把已识别成品全部打成复核。

    只在已有款式缺少依据时补全：优先取描述/视觉依据中包含该款式词的短句，
    否则回退到整段视觉依据/描述；仍为空则保留 missing_style_evidence 复核原因。
    补全后重算 need_review/recommendation_eligible，其他复核原因保持不变。
    """
    if not isinstance(data, dict):
        return data
    styles = [str(s) for s in (data.get("styles") or [])]
    if not styles:
        return data
    existing = data.get("style_evidence") if isinstance(data.get("style_evidence"), dict) else {}
    evidence = {str(k): str(v) for k, v in existing.items() if str(v).strip()}
    visual = str(data.get("visual_evidence") or "").strip()
    desc = str(data.get("description") or "").strip()
    source_text = " ".join(part for part in (visual, desc) if part)
    clauses = re.split(r"[，。；,.!;！？?\n]", source_text)
    changed = False
    for style in styles:
        if evidence.get(style):
            continue
        matches = [c.strip() for c in clauses if style and style in c and c.strip()]
        fallback = matches[0] if matches else (visual or desc)
        if fallback:
            evidence[style] = fallback[:EVIDENCE_LIMIT]
            changed = True
    data["style_evidence"] = {k: v for k, v in evidence.items() if k in styles}
    if not changed:
        return data
    reasons = [r for r in (data.get("review_reasons") or [])
               if not (str(r).startswith("missing_style_evidence:")
                       and str(r).split(":", 1)[1] in data["style_evidence"])]
    data["review_reasons"] = reasons
    data["need_review"] = bool(
        reasons or data.get("content_type") == "unknown"
        or float(data.get("confidence", 1.0) or 0) < 0.75
        or data.get("image_quality") in ("low", "unknown")
    )
    data["recommendation_eligible"] = bool(
        data.get("is_nail_art") and data.get("content_type") == "finished"
        and data.get("design_visibility") == "clear" and not data.get("has_face")
        and not data["need_review"]
    )
    return data


def resolve_content_type(content_type, evidence):
    """finished 但视觉/文字证据明确指向制作过程时纠正为 process。"""
    if content_type == "finished" and process_cues(evidence):
        return "process", True
    return content_type, False


#: 比 PROCESS_CUES 更严格的制作过程证据：只用于历史复核队列的自动纠偏，
#: 避免“背景里有一些美甲工具/手里拿着杯子”这类成品描述被误改成过程。
STRONG_PROCESS_CUES = (
    r"正在[^，。；,.!;！？?\n]{0,10}(?:涂抹|涂|刷|画|打磨|修|贴|粘|照灯|烤灯|制作|上色|操作|建构|封层|吸|点|推|处理|使用(?:工具|刷|笔|磁铁|手套))",
    r"制作过程|施工中|操作中|制作中|教程|速通|划重点|手把手|教你|教学|学会|轻松搞定|第[一二三四五六七八九十\d]+步|接下来|然后再",
    r"(?:拿着|握着|手持)[^，。；,.!;！？?\n]{0,12}(?:工具|刷子|刷头|笔|磁铁)[^，。；,.!;！？?\n]{0,12}(?:涂抹|涂|刷|操作|处理|描|画|吸|照)",
    r"(?:蘸取|沾取|刷上封层|涂封层|涂匀|上封层|未干透|刚涂到一半|涂到一半)",
    r"(?:戴着手套|手部戴着[^，。；]{0,8}手套)[^，。；,.!;！？?\n]{0,20}(?:使用|处理|涂抹|操作|制作)",
    r"(?:甲油胶瓶|胶瓶|刷头|刷子|磁铁|打磨机|死皮剪|钢推)[^，。；,.!;！？?\n]{0,10}(?:正在|涂抹|刷|照|操作|处理)",
    r"照灯后(?:可以)?再|烤灯后(?:可以)?再",
)


def strong_process_cues(evidence):
    """只认明确的制作动作/步骤/教程线索，忽略仅有工具背景或成品展示的描述。"""
    clauses = re.split(r"[，。；,.!;！？?\n]", str(evidence or ""))
    positive = " ".join(c for c in clauses if not _NEGATION.search(c))
    return any(re.search(pattern, positive) for pattern in STRONG_PROCESS_CUES)


def apply_content_correction(data, extra_evidence="", *, force=False,
                             source="evidence_correction"):
    """打标后（含 OCR 文字附加后/复核后）按证据纠偏 finished→process。

    保留原值与来源，清空成品专属标签，并强制进入复核，不静默改动或提升推荐资格。
    """
    if not isinstance(data, dict) or data.get("content_type") != "finished":
        return data
    evidence = " ".join(str(data.get(key) or "") for key in
                        ("description", "visual_evidence", "inference_evidence", "text"))
    if extra_evidence:
        evidence += " " + str(extra_evidence)
    resolved, corrected = resolve_content_type("finished", evidence)
    if not (force or corrected):
        return data
    data["content_type_original"] = "finished"
    data["content_type"] = "process"
    data["content_type_source"] = source
    for key in ("colors", "styles", "decorations", "finish"):
        data[key] = []
    data["nail_shape"] = data["nail_length"] = "未知"
    data["style_evidence"] = {}
    reasons = list(data.get("review_reasons") or [])
    if "content_type_process_evidence" not in reasons:
        reasons.append("content_type_process_evidence")
    data["review_reasons"] = reasons
    data["need_review"] = True
    data["recommendation_eligible"] = False
    return data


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


TEXT_LIMIT = 300


def normalize_text(value):
    """图片文字的规范化：只保留可读字符，合并空白，限制长度。

    没有文字是合法结果（空串），不返回 null，避免界面出现 "None"。
    """
    if value is None:
        return ""
    text = str(value)
    # 控制字符（换行、制表符保留为空格）与零宽字符都去掉
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", text)
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:TEXT_LIMIT]


class TagsV2(Tags):
    content_type: Literal["finished","process","product","unrelated","unknown"]
    nail_part: Literal["hand","foot","both","unknown"]
    design_visibility: Literal["clear","partial","none","unknown"]
    # 画面中是否出现真实人脸（不把手指/指甲图案当人脸）；有人脸的素材不作为合格成品
    has_face: bool = False
    # 这里原本写的是 `Field(max_length=6)`：对 dict 来说那是"最多 6 个键"，
    # 模型只要给第 7 个款式写了依据，整条结果就会被判为校验失败（真实发生过）。
    # 键数不该决定成败：真正生效的款式由 styles（≤6）决定，result() 也会再过滤一次。
    style_evidence: dict[str, str] = Field(default_factory=dict)
    # 图片里真实可见的文字（水印、店名、款式名、话题）；没有文字就是空串。
    # 默认空串是为了兼容历史 payload，不重跑老数据也不会解析失败。
    text: str = ""

    @field_validator("style_evidence")
    @classmethod
    def _trim_style_evidence(cls, value):
        return {str(key): normalize_text(str(text))[:EVIDENCE_LIMIT]
                for key, text in (value or {}).items()}

    def result(self):
        data = super().result()
        data["text"] = normalize_text(data.get("text"))
        data["has_face"] = bool(data.get("has_face", False))
        issues = []
        evidence = " ".join(str(part or "") for part in
                            (self.description, self.visual_evidence, self.text))
        resolved_type, type_corrected = resolve_content_type(data["content_type"], evidence)
        if type_corrected:
            data["content_type_original"] = data["content_type"]
            data["content_type"] = resolved_type
            data["content_type_source"] = "evidence_correction"
            issues.append("content_type_process_evidence")
        ctype = data["content_type"]
        if ctype in ('finished','process'):
            resolved, corrected = resolve_part(self.nail_part,
                                               self.description + ' ' + self.visual_evidence)
            if corrected:
                # 证据与结论矛盾时按解剖证据纠正，保留原值与复核原因，不静默改数据
                data['nail_part'] = resolved
                data['nail_part_original'] = self.nail_part
                data['nail_part_source'] = 'evidence_correction'
                issues.append('nail_part_evidence_conflict')
            if data['nail_part'] == 'unknown':
                issues.append('nail_part_unknown')
        if self.is_nail_art != (ctype in ("finished","process")) and ctype != "unknown":
            issues.append("content_type_conflict")
        if ctype == "finished" and self.design_visibility != "clear":
            issues.append("finished_design_not_clear")
        if ctype == "finished" and not self.colors:
            issues.append("missing_color")
        for style in data["styles"]:
            if not self.style_evidence.get(style,"").strip():
                issues.append("missing_style_evidence:" + style)
        if "纯色" in data["styles"] and set(data["styles"]) & {"渐变","晕染","法式"}:
            issues.append("potential_style_conflict")
        if {"亮面","哑光"} <= set(data["finish"]):
            issues.append("mixed_finish_review")
        if ctype != "finished" or self.design_visibility != "clear":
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
        data["need_review"] = bool(issues or ctype == "unknown" or self.confidence < 0.75 or self.image_quality in ("low","unknown"))
        data["recommendation_eligible"] = bool(self.is_nail_art and ctype == "finished" and self.design_visibility == "clear" and not data["has_face"] and not data["need_review"])
        return data
