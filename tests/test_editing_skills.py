"""EDIT2-BR-003：Skill 加载（manifest、版本、digest、只读加载与运行快照）。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from nail_media.service.editing.agent import skill_loader

ROOT = Path(__file__).resolve().parents[1]
SKILL_NAMES = [
    "nail-editing-planner", "nail-editing-smart-crop", "nail-editing-background",
    "nail-editing-quality", "nail-editing-review", "nail-editing-display",
]


def build_skill(base: Path, name="nail-editing-demo", version="1.0.0") -> Path:
    folder = base / name
    (folder / "prompts").mkdir(parents=True)
    (folder / "schemas").mkdir(parents=True)
    files = {
        "SKILL.md": "# demo\n",
        "prompts/system.md": "只输出 JSON\n",
        "schemas/output.schema.json": json.dumps({"type": "object"}) + "\n",
        "references/rules.md": "规则\n",
    }
    (folder / "references").mkdir()
    digests = {}
    for rel, content in files.items():
        path = folder / rel
        path.write_text(content, encoding="utf-8")
        digests[rel] = hashlib.sha256(content.encode()).hexdigest()
    aggregate = hashlib.sha256(json.dumps(
        {key: digests[key] for key in sorted(digests)},
        sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    manifest = {
        "name": name, "version": version, "status": "proposed",
        "entrypoint": "SKILL.md", "schema": "schemas/output.schema.json",
        "files": digests, "hash": aggregate,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    return folder


def rewrite_manifest(folder: Path, **updates):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    manifest.update(updates)
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_bundled_six_skills_load_with_digests_and_readonly_access():
    assert len(SKILL_NAMES) == 6
    loaded = skill_loader.load_all(root=ROOT / "nail-media-skills")
    assert sorted(loaded) == sorted(SKILL_NAMES)
    for name, skill in loaded.items():
        assert skill.name == name
        assert skill.version == "1.0.0"
        assert len(skill.digest) == 64
        assert skill.entrypoint().strip()
        assert isinstance(skill.schema(), dict)
        assert skill.rules().strip()
        # 只读加载：文件内容/哈希不被加载器改写
        before = {rel: path.read_bytes() for rel, path in skill.files.items()}
        skill_loader.load_all(root=ROOT / "nail-media-skills")
        after = {rel: path.read_bytes() for rel, path in skill.files.items()}
        assert before == after


def test_skill_snapshot_is_stable_and_changes_with_content(tmp_path):
    folder = build_skill(tmp_path)
    skill = skill_loader.load("nail-editing-demo", root=tmp_path)
    snap = skill.snapshot()
    assert snap == {"name": "nail-editing-demo", "version": "1.0.0", "digest": skill.digest}
    assert skill_loader.skills_digest([skill]) == skill.digest
    (folder / "prompts/system.md").write_text("新的提示词\n", encoding="utf-8")
    with pytest.raises(skill_loader.SkillUnavailableError) as error:
        skill_loader.load("nail-editing-demo", root=tmp_path)
    assert error.value.code == "HASH_MISMATCH"


def test_version_pinning_and_mismatch(tmp_path):
    build_skill(tmp_path, version="1.2.0")
    skill = skill_loader.load("nail-editing-demo", root=tmp_path, version="1.2.0")
    assert skill.version == "1.2.0"
    with pytest.raises(skill_loader.SkillUnavailableError) as error:
        skill_loader.load("nail-editing-demo", root=tmp_path, version="9.9.9")
    assert error.value.code == "VERSION_MISMATCH"


def test_missing_manifest_and_bad_name(tmp_path):
    with pytest.raises(skill_loader.SkillUnavailableError) as error:
        skill_loader.load("nope", root=tmp_path)
    assert error.value.code == "MISSING_MANIFEST"
    for bad in ("../etc", "a/b", "", "..", "nail-editing-demo/../../x"):
        with pytest.raises(skill_loader.SkillUnavailableError) as error:
            skill_loader.load(bad, root=tmp_path)
        assert error.value.code in ("INVALID_SKILL_NAME", "MISSING_MANIFEST")


def test_tampered_file_and_aggregate_hash_are_rejected(tmp_path):
    folder = build_skill(tmp_path)
    (folder / "references/rules.md").write_text("被篡改\n", encoding="utf-8")
    with pytest.raises(skill_loader.SkillUnavailableError) as error:
        skill_loader.load("nail-editing-demo", root=tmp_path)
    assert error.value.code == "HASH_MISMATCH"

    clean = build_skill(tmp_path, name="nail-editing-clean")
    manifest = json.loads((clean / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["extra.md"] = hashlib.sha256(b"x").hexdigest()
    (clean / "extra.md").write_text("x", encoding="utf-8")
    manifest["hash"] = "0" * 64
    (clean / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(skill_loader.SkillUnavailableError) as error:
        skill_loader.load("nail-editing-clean", root=tmp_path)
    assert error.value.code == "HASH_MISMATCH"


def test_unsafe_paths_and_symlinks_are_rejected(tmp_path):
    folder = build_skill(tmp_path)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for bad in ("../escape.md", "/etc/passwd", "prompts\\system.md", "missing.md"):
        broken = build_skill(tmp_path, name=f"nail-editing-bad{abs(hash(bad)) % 1000}")
        data = json.loads((broken / "manifest.json").read_text(encoding="utf-8"))
        data["files"][bad] = hashlib.sha256(b"x").hexdigest()
        (broken / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(skill_loader.SkillUnavailableError) as error:
            skill_loader.load(broken.name, root=tmp_path)
        assert error.value.code in ("UNSAFE_PATH", "MISSING_FILE")

    outside = tmp_path / "secret.md"
    outside.write_text("secret", encoding="utf-8")
    link_dir = build_skill(tmp_path, name="nail-editing-link")
    link = link_dir / "references" / "rules.md"
    link.unlink()
    link.symlink_to(outside)
    manifest = json.loads((link_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["references/rules.md"] = hashlib.sha256(b"secret").hexdigest()
    (link_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(skill_loader.SkillUnavailableError) as error:
        skill_loader.load("nail-editing-link", root=tmp_path)
    assert error.value.code == "UNSAFE_PATH"


def test_unknown_resource_and_no_code_execution(tmp_path):
    folder = build_skill(tmp_path)
    skill = skill_loader.load("nail-editing-demo", root=tmp_path)
    with pytest.raises(skill_loader.SkillUnavailableError) as error:
        skill.read_text("nope.md")
    assert error.value.code == "UNKNOWN_RESOURCE"
    # 未声明/未声明的脚本不会被 import 或执行
    marker = tmp_path / "executed.txt"
    (folder / "evil.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('x')\n", encoding="utf-8")
    skill_loader.load("nail-editing-demo", root=tmp_path)
    assert not marker.exists()


def test_invalid_manifest_structure_is_rejected(tmp_path):
    folder = build_skill(tmp_path, name="nail-editing-broken")
    bad_manifests = [
        {"name": "wrong-name", "version": "1.0.0", "files": {"SKILL.md": "a" * 64}, "hash": "a" * 64},
        {"name": "nail-editing-broken", "version": "v1", "files": {"SKILL.md": "a" * 64}, "hash": "a" * 64},
        {"name": "nail-editing-broken", "version": "1.0.0", "files": {}, "hash": "a" * 64},
        {"name": "nail-editing-broken", "version": "1.0.0", "files": {"SKILL.md": "bad"}, "hash": "a" * 64},
        {"name": "nail-editing-broken", "version": "1.0.0", "files": {"SKILL.md": "a" * 64},
         "hash": "a" * 64, "entrypoint": "NOPE.md"},
    ]
    for item in bad_manifests:
        (folder / "manifest.json").write_text(json.dumps(item), encoding="utf-8")
        with pytest.raises(skill_loader.SkillUnavailableError):
            skill_loader.load("nail-editing-broken", root=tmp_path)
    (folder / "manifest.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(skill_loader.SkillUnavailableError) as error:
        skill_loader.load("nail-editing-broken", root=tmp_path)
    assert error.value.code == "INVALID_MANIFEST"
