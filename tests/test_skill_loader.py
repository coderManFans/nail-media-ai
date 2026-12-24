"""N03 Skill 打包与加载测试：只校验静态资源，不执行 Skill 内代码。"""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from nail_media.model.recognition_schema import RecognitionOutput
from nail_media.service.recognition import skill_loader as sl
from nail_media.tool.vision.recognition_validator import validate

SKILL_DIR = Path("nail-media-skills/nail-image-recognition")


@pytest.fixture
def skill_copy(tmp_path):
    target = tmp_path / "nail-media-skills" / "nail-image-recognition"
    shutil.copytree(SKILL_DIR, target)
    return tmp_path / "nail-media-skills"


def test_loads_and_exposes_resources(tmp_path):
    skill = sl.load(root=SKILL_DIR.parent)
    assert skill.version == "0.1.0"
    assert len(skill.hash) == 64
    assert "SINGLE_NAIL" in skill.prompt("recognize")
    assert "前缘" in skill.reference("rules")
    assert skill.output_schema()["properties"]["nail_shape"]["enum"][0] == "短圆甲"
    labels = {item["label"] for item in skill.assets()}
    assert labels == {"方甲", "方圆甲", "短圆甲", "圆甲", "杏仁甲", "尖甲", "棺材甲"}
    assert all(item["approved"] is False for item in skill.assets())
    assert skill.path("SKILL.md").is_file()


def test_manifest_matches_package_content():
    manifest = json.loads((SKILL_DIR / "manifest.json").read_text(encoding="utf-8"))
    for relpath, expected in manifest["files"].items():
        assert hashlib.sha256((SKILL_DIR / relpath).read_bytes()).hexdigest() == expected, relpath
    aggregate = hashlib.sha256(json.dumps(manifest["files"], sort_keys=True,
                                         separators=(",", ":")).encode()).hexdigest()
    assert manifest["hash"] == aggregate


def test_loaded_skill_is_immutable():
    skill = sl.load(root=SKILL_DIR.parent)
    with pytest.raises(Exception):
        skill.version = "9.9.9"


def test_schema_matches_business_model():
    skill = sl.load(root=SKILL_DIR.parent)
    schema = skill.output_schema()
    model = RecognitionOutput.model_json_schema()
    assert set(schema["properties"]) == set(model["properties"])
    assert schema["properties"]["nail_shape"]["enum"] == model["properties"]["nail_shape"]["enum"]
    assert skill.read_json("examples/valid.json") is not None


@pytest.mark.parametrize("example, expected", [
    ("valid.json", []),
    ("invalid_single_nail.json", ["SINGLE_NAIL_NOT_MARKED"]),
])
def test_examples_drive_validator(example, expected):
    skill = sl.load(root=SKILL_DIR.parent)
    output = RecognitionOutput.model_validate(skill.read_json(f"examples/{example}"))
    assert validate(output) == expected


def test_tampered_file_is_rejected(skill_copy):
    target = skill_copy / "nail-image-recognition" / "references" / "rules.md"
    target.write_text(target.read_text(encoding="utf-8") + "\n篡改\n", encoding="utf-8")
    with pytest.raises(sl.SkillUnavailableError) as exc:
        sl.load(root=skill_copy)
    assert exc.value.code == "HASH_MISMATCH"


def test_missing_file_is_rejected(skill_copy):
    (skill_copy / "nail-image-recognition" / "prompts" / "review.md").unlink()
    with pytest.raises(sl.SkillUnavailableError) as exc:
        sl.load(root=skill_copy)
    assert exc.value.code == "MISSING_FILE"


def test_path_traversal_in_manifest_is_rejected(skill_copy):
    manifest_path = skill_copy / "nail-image-recognition" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["../outside.md"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(sl.SkillUnavailableError) as exc:
        sl.load(root=skill_copy)
    assert exc.value.code == "UNSAFE_PATH"


def test_symlink_is_rejected(skill_copy):
    target = skill_copy / "nail-image-recognition" / "prompts" / "review.md"
    outside = skill_copy / "outside.md"
    outside.write_text("evil", encoding="utf-8")
    target.unlink()
    target.symlink_to(outside)
    with pytest.raises(sl.SkillUnavailableError) as exc:
        sl.load(root=skill_copy)
    assert exc.value.code == "UNSAFE_PATH"


def test_version_mismatch_and_missing_manifest(skill_copy, tmp_path):
    with pytest.raises(sl.SkillUnavailableError) as exc:
        sl.load(version="9.9.9", root=skill_copy)
    assert exc.value.code == "VERSION_MISMATCH"
    with pytest.raises(sl.SkillUnavailableError) as exc:
        sl.load(root=tmp_path / "empty")
    assert exc.value.code == "MISSING_MANIFEST"


def test_invalid_manifest_payload(skill_copy):
    manifest_path = skill_copy / "nail-image-recognition" / "manifest.json"
    manifest_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(sl.SkillUnavailableError) as exc:
        sl.load(root=skill_copy)
    assert exc.value.code == "INVALID_MANIFEST"
    manifest_path.write_text(json.dumps({"version": "0.1.0", "files": {}}), encoding="utf-8")
    with pytest.raises(sl.SkillUnavailableError) as exc:
        sl.load(root=skill_copy)
    assert exc.value.code == "INVALID_MANIFEST"


def test_unknown_resource_is_reported():
    skill = sl.load(root=SKILL_DIR.parent)
    with pytest.raises(sl.SkillUnavailableError) as exc:
        skill.read_text("references/missing.md")
    assert exc.value.code == "UNKNOWN_RESOURCE"


def test_business_tools_work_without_skill(tmp_path, monkeypatch):
    """REC-BR-006：Skill 资源缺失时，业务工具（契约/校验）仍可独立使用。"""
    from nail_media.model.recognition_schema import RecognitionOutput
    from nail_media.tool.vision.recognition_validator import validate

    with pytest.raises(sl.SkillUnavailableError):
        sl.load(root=tmp_path / "absent")
    output = RecognitionOutput.model_validate(json.loads((SKILL_DIR / "examples/valid.json").read_text()))
    assert validate(output) == []
