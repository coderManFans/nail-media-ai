"""加工 Skill 加载器（EDIT2-BR-003）：只读静态资源、manifest/版本/digest 校验与快照。

约束：
- 只读取 manifest.json 声明的文件，逐文件校验 sha256 与聚合哈希；
- 拒绝越界路径、符号链接、缺失文件、版本不符、非法 manifest；
- 不 import、不 exec Skill 内任何代码；
- 加载器绝不改写 Skill 目录（只读）。
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_ROOT = REPO_ROOT / "nail-media-skills"
SKILL_NAMES = (
    "nail-editing-planner",
    "nail-editing-smart-crop",
    "nail-editing-background",
    "nail-editing-quality",
    "nail-editing-review",
    "nail-editing-display",
)
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class SkillUnavailableError(RuntimeError):
    """Skill 不可用；code 为稳定问题码，供上层降级与告警。"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class LoadedSkill:
    name: str
    version: str
    digest: str
    root: Path
    files: dict[str, Path] = field(default_factory=dict)
    manifest: dict = field(default_factory=dict)

    def path(self, relpath: str) -> Path:
        try:
            return self.files[relpath]
        except KeyError:
            raise SkillUnavailableError("UNKNOWN_RESOURCE", relpath) from None

    def read_text(self, relpath: str) -> str:
        return self.path(relpath).read_text(encoding="utf-8")

    def read_json(self, relpath: str):
        try:
            return json.loads(self.read_text(relpath))
        except json.JSONDecodeError as error:
            raise SkillUnavailableError("INVALID_JSON", f"{relpath}: {error}") from None

    def entrypoint(self) -> str:
        rel = str(self.manifest.get("entrypoint") or "SKILL.md")
        return self.read_text(rel)

    def schema(self) -> dict:
        rel = str(self.manifest.get("schema") or "schemas/output.schema.json")
        data = self.read_json(rel)
        if not isinstance(data, dict):
            raise SkillUnavailableError("INVALID_SCHEMA", rel)
        return data

    def prompt(self) -> str:
        if "prompts/system.md" in self.files:
            return self.read_text("prompts/system.md")
        return self.entrypoint()

    def rules(self) -> str:
        if "references/rules.md" in self.files:
            return self.read_text("references/rules.md")
        return ""

    def snapshot(self) -> dict:
        return {"name": self.name, "version": self.version, "digest": self.digest}


def _resolve_inside(skill_dir: Path, relpath: str) -> Path:
    if (not isinstance(relpath, str) or not relpath or relpath.startswith("/")
            or "\\" in relpath or ".." in Path(relpath).parts):
        raise SkillUnavailableError("UNSAFE_PATH", str(relpath))
    root = skill_dir.resolve()
    candidate = skill_dir / relpath
    # 逐级检查符号链接，避免父目录链接绕过
    current = skill_dir
    for part in Path(relpath).parts:
        current = current / part
        if current.is_symlink():
            raise SkillUnavailableError("UNSAFE_PATH", f"符号链接 {relpath}")
    resolved = candidate.resolve()
    if resolved != root and root not in resolved.parents:
        raise SkillUnavailableError("UNSAFE_PATH", relpath)
    return resolved


def load(name: str, *, version: str | None = None, root: Path | str = DEFAULT_ROOT,
         expected_digest: str | None = None) -> LoadedSkill:
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise SkillUnavailableError("INVALID_SKILL_NAME", str(name))
    skills_root = Path(root).resolve()
    skill_dir = skills_root / name
    if skill_dir.is_symlink():
        raise SkillUnavailableError("UNSAFE_PATH", f"符号链接 {name}")
    manifest_path = skill_dir / "manifest.json"
    if manifest_path.is_symlink():
        raise SkillUnavailableError("UNSAFE_PATH", "manifest.json 是符号链接")
    if not manifest_path.is_file():
        raise SkillUnavailableError("MISSING_MANIFEST", str(manifest_path))
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as error:
        raise SkillUnavailableError("INVALID_MANIFEST", str(error)) from None
    if not isinstance(manifest, dict):
        raise SkillUnavailableError("INVALID_MANIFEST", "manifest 必须是对象")
    if manifest.get("name") != name:
        raise SkillUnavailableError("INVALID_MANIFEST", "manifest.name 与目录名不一致")
    declared_version = manifest.get("version")
    if not isinstance(declared_version, str) or not _VERSION_RE.fullmatch(declared_version):
        raise SkillUnavailableError("INVALID_MANIFEST", "version 必须是 x.y.z")
    if version is not None and declared_version != version:
        raise SkillUnavailableError(
            "VERSION_MISMATCH", f"期望 {version}，实际 {declared_version}")
    declared = manifest.get("files")
    if not isinstance(declared, dict) or not declared:
        raise SkillUnavailableError("INVALID_MANIFEST", "files 为空或结构不合法")
    for rel, digest in declared.items():
        if not isinstance(rel, str) or not rel:
            raise SkillUnavailableError("INVALID_MANIFEST", "files 路径不合法")
        if not isinstance(digest, str) or not _SHA_RE.fullmatch(digest):
            raise SkillUnavailableError("INVALID_MANIFEST", f"{rel} 的 digest 不合法")
    for key in ("entrypoint", "schema"):
        value = manifest.get(key)
        if value is not None and value not in declared:
            raise SkillUnavailableError("INVALID_MANIFEST", f"{key} 未在 files 中声明")

    files: dict[str, Path] = {}
    for relpath in sorted(declared):
        path = _resolve_inside(skill_dir, relpath)
        if not path.is_file():
            raise SkillUnavailableError("MISSING_FILE", relpath)
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != declared[relpath]:
            raise SkillUnavailableError("HASH_MISMATCH", relpath)
        files[relpath] = path

    aggregate = hashlib.sha256(json.dumps(
        {key: declared[key] for key in sorted(declared)},
        sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if aggregate != manifest.get("hash"):
        raise SkillUnavailableError("HASH_MISMATCH", "聚合哈希不符")
    if expected_digest is not None and expected_digest != aggregate:
        raise SkillUnavailableError("DIGEST_MISMATCH", "与运行快照 digest 不一致")
    return LoadedSkill(name=name, version=declared_version, digest=aggregate,
                       root=skill_dir, files=files, manifest=manifest)


def load_all(*, names: Iterable[str] = SKILL_NAMES, root: Path | str = DEFAULT_ROOT,
             version: str | None = None) -> dict[str, LoadedSkill]:
    loaded: dict[str, LoadedSkill] = {}
    for name in names:
        loaded[name] = load(name, version=version, root=root)
    return loaded


def skills_digest(skills: Iterable[LoadedSkill]) -> str:
    """运行快照 digest：单 Skill 即其内容 digest；多 Skill 按名称排序聚合哈希。"""
    items = sorted(skills, key=lambda skill: skill.name)
    if not items:
        raise SkillUnavailableError("NO_SKILLS", "至少需要一个 Skill")
    if len(items) == 1:
        return items[0].digest
    entries = [{"name": skill.name, "version": skill.version, "digest": skill.digest}
               for skill in items]
    payload = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
