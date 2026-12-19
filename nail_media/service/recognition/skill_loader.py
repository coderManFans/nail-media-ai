"""Skill 加载器：把 nail-image-recognition 当作**只读静态资源**加载。

约束：
- 只读 `manifest.json` 声明的文件，逐文件校验 sha256 与聚合哈希；
- 拒绝越界路径、符号链接、缺失文件、版本不符；
- 不 import、不 exec Skill 内任何代码（`scripts/` 仅供人/CLI 使用）；
- 业务链路不因 Skill 缺失而崩溃：调用方按 `SkillUnavailableError.code` 降级。
"""
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ROOT = Path("nail-media-skills")
SKILL_NAME = "nail-image-recognition"


class SkillUnavailableError(RuntimeError):
    """Skill 不可用；`code` 为稳定问题码，供上层降级与告警使用。"""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class LoadedSkill:
    version: str
    hash: str
    root: Path
    files: dict = field(default_factory=dict)

    def path(self, relpath):
        try:
            return self.files[relpath]
        except KeyError:
            raise SkillUnavailableError("UNKNOWN_RESOURCE", relpath) from None

    def read_text(self, relpath):
        return self.path(relpath).read_text(encoding="utf-8")

    def read_json(self, relpath):
        return json.loads(self.read_text(relpath))

    def prompt(self, name):
        return self.read_text(f"prompts/{name}.md")

    def reference(self, name):
        return self.read_text(f"references/{name}.md")

    def output_schema(self):
        return self.read_json("schemas/output.schema.json")

    def assets(self):
        return self.read_json("assets/index.json")


def _resolve(skill_dir, relpath):
    if not isinstance(relpath, str) or not relpath or relpath.startswith("/") or "\\" in relpath:
        raise SkillUnavailableError("UNSAFE_PATH", str(relpath))
    target = (skill_dir / relpath)
    resolved = target.resolve()
    if skill_dir.resolve() not in resolved.parents and resolved != skill_dir.resolve():
        raise SkillUnavailableError("UNSAFE_PATH", relpath)
    return resolved


def load(version=None, root=DEFAULT_ROOT, name=SKILL_NAME):
    skill_dir = Path(root) / name
    manifest_path = skill_dir / "manifest.json"
    if not manifest_path.is_file():
        raise SkillUnavailableError("MISSING_MANIFEST", str(manifest_path))
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SkillUnavailableError("INVALID_MANIFEST", str(exc)) from None
    declared = manifest.get("files")
    if not isinstance(declared, dict) or not declared:
        raise SkillUnavailableError("INVALID_MANIFEST", "files 为空")
    if version is not None and manifest.get("version") != version:
        raise SkillUnavailableError("VERSION_MISMATCH", f"期望 {version}，实际 {manifest.get('version')}")

    files = {}
    for relpath, expected in sorted(declared.items()):
        path = _resolve(skill_dir, relpath)
        if path.is_symlink():
            raise SkillUnavailableError("UNSAFE_PATH", f"符号链接 {relpath}")
        if not path.is_file():
            raise SkillUnavailableError("MISSING_FILE", relpath)
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise SkillUnavailableError("HASH_MISMATCH", relpath)
        files[relpath] = path

    aggregate = hashlib.sha256(
        json.dumps({key: declared[key] for key in sorted(declared)},
                   sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if aggregate != manifest.get("hash"):
        raise SkillUnavailableError("HASH_MISMATCH", "聚合哈希不符")

    return LoadedSkill(version=manifest["version"], hash=aggregate, root=skill_dir, files=files)