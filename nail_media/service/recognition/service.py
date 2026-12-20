"""V3 识别服务编排：Skill → 模型适配器 → 契约校验 → append-only 记录。

设计要点：
- Skill 缺失不静默降级到 V2，直接抛 `RecognitionUnavailable`（REC-BR-006）；
- 模型只提供候选，是否入库由 `recognition_validator` 的确定性规则决定；
- 任何一次调用都写一条 `recognition_runs`（含失败），不改 `image_tags`；
- 分析器通过构造参数注入，测试用假实现，真实模型不进单测。
"""
import uuid
from dataclasses import dataclass

from pydantic import ValidationError

from nail_media.model.recognition_schema import (SINGLE_NAIL, RecognitionOutput, RecognitionRun)
from nail_media.repository.recognition_runs import RecognitionRuns
from nail_media.service.recognition import capabilities, measurement, skill_loader
from nail_media.tool.vision.recognition_validator import validate

DEFAULT_MODEL = "qwen2.5vl:7b"
SKILL_PROMPT = "recognize"


class RecognitionUnavailable(RuntimeError):
    """识别链路不可用（Skill 缺失/校验失败），调用方必须显式处理。"""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass
class RunResult:
    run_id: str
    status: str
    output: dict | None
    issues: list
    strategy_version: str
    skill_hash: str


def default_analyzer():
    """默认分析器（本地 Ollama）；延迟导入，避免 api 层直接依赖 tool 层。"""
    from nail_media.tool.llm import recognition_client
    return recognition_client.analyze


class RecognitionService:
    def __init__(self, analyzer=None, runs=None, *, skill_root=skill_loader.DEFAULT_ROOT,
                 model=DEFAULT_MODEL, skill_version=None):
        self.analyzer = analyzer
        if runs is None:
            raise ValueError("RecognitionService 需要 runs 存储")
        self.runs = runs if isinstance(runs, RecognitionRuns) else RecognitionRuns(runs)
        self.skill_root = skill_root
        self.model = model
        self.skill_version = skill_version

    def load_skill(self):
        try:
            return skill_loader.load(version=self.skill_version, root=self.skill_root)
        except skill_loader.SkillUnavailableError as exc:
            raise RecognitionUnavailable("SKILL_UNAVAILABLE", f"{exc.code}:{exc.detail}") from exc

    def strategy_version(self, skill):
        return f"v3:{skill.hash}"

    def run(self, image_sha, image_path, *, content_type=None, design_visibility=None,
            model=None, run_id=None, references=(), keypoints=None, detector=None):
        """跑一次 V3。

        `references` 是有序参考图（IMAGE_1..n）；模型不支持多图时降级为文字规则并记录原因
        （REC-BR-005）。`keypoints` 是可靠关键点；`detector` 用于自动获取关键点（默认关闭），
        两者都没有时几何测量一律"不可测量"，不接受模型自己写的比例（REC-BR-004）。
        """
        skill = self.load_skill()
        model = model or self.model
        strategy = self.strategy_version(skill)
        run_id = run_id or uuid.uuid4().hex
        prompt = skill.prompt(SKILL_PROMPT)
        schema = skill.output_schema()
        references = capabilities.normalize_references(references)
        flags: list[str] = []
        degraded = capabilities.degradation_reason(model, references)
        if degraded:
            # 降级：参考图不发给模型，但必须把这件事记下来，并给出文字规则说明
            prompt = (prompt + "\n\n## 参考图不可用（降级）\n"
                      "当前模型无法接收多张参考图，请只依据目标图与上面的文字规则判断；"
                      "不要假设你看到了参考图。")
            references = []
            flags.append(degraded)

        analyzer = self.analyzer or default_analyzer()
        record = {"run_id": run_id, "image_sha": image_sha, "model": model,
                  "strategy_version": strategy, "skill_hash": skill.hash, "flags": flags}
        try:
            payload = analyzer(image_path, prompt=prompt, schema=schema, model=model,
                               references=references)
        except Exception as exc:  # 模型/IO 失败必须留痕，不能静默
            record.update(status="failed", output=None, issues=[], error=f"{type(exc).__name__}: {exc}")
            self.runs.record(record)
            return RunResult(run_id, "failed", None, [], strategy, skill.hash)

        try:
            output = RecognitionOutput.model_validate(payload)
        except ValidationError as exc:
            record.update(status="failed", output=None, issues=["SCHEMA_INVALID"],
                          error=f"SCHEMA_INVALID: {exc.error_count()} errors")
            self.runs.record(record)
            return RunResult(run_id, "failed", None, ["SCHEMA_INVALID"], strategy, skill.hash)

        # 几何测量：只认可靠关键点；模型自报的 ratio/measurement_status 一律覆盖
        decision = measurement.measure(keypoints, image_path=image_path,
                                       detector=detector or (measurement.default_detector()
                                                             if measurement.detector_enabled() else None))
        flags.extend(measurement.apply_to(output, decision))
        record["flags"] = flags
        record["measurement"] = decision

        issues = validate(output, content_type=content_type, design_visibility=design_visibility)
        if output.visible_nails == 1 and SINGLE_NAIL not in output.review_reasons:
            issues = sorted(set(issues) | {SINGLE_NAIL})
        status = "review" if issues else "success"
        data = output.normalized()
        record.update(status=status, output=data, issues=issues, error=None)
        self.runs.record(record)
        return RunResult(run_id, status, data, issues, strategy, skill.hash)


def build_run(payload):
    """把服务返回结果转成可持久化的运行记录模型（供接口层复用）。"""
    return RecognitionRun.model_validate(payload)