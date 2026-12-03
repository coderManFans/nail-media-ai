import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sdd_validator", ROOT / "sdd/scripts/validate.py")
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)

def test_repository_structure():
    result = validator.validate(ROOT)
    assert not result["errors"], result
    assert any("Unverified" in w for w in result["warnings"])

def test_missing_test_nodes():
    result = validator.validate(ROOT, collected=[])
    assert any("Unknown test node" in e for e in result["errors"])

def test_strict_rejects_drafts():
    result = validator.validate(ROOT, strict=True)
    assert result["errors"]

import shutil
import pytest

@pytest.fixture
def project(tmp_path, monkeypatch):
    shutil.copytree(ROOT / "sdd", tmp_path / "sdd")
    idx = json.loads((tmp_path / "sdd/specs/index.json").read_text())
    for domain in idx["domains"].values():
        for path in domain["source_paths"] + domain["test_paths"]:
            p = tmp_path / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.touch()
    monkeypatch.setattr(validator.subprocess, "run", lambda *a, **kw: type("Result", (), {"returncode": 0})())
    return tmp_path

def mutate(path, fn):
    obj = json.loads(path.read_text())
    fn(obj)
    path.write_text(json.dumps(obj))

@pytest.mark.parametrize("value", ["missing.md", "../outside.md"])
def test_bad_index_path(project, value):
    mutate(project / "sdd/config.json", lambda c: c.update(index=value))
    assert any("Missing or unsafe path" in e for e in validator.validate(project)["errors"])

def test_invalid_json(project):
    (project / "sdd/config.json").write_text("{")
    assert validator.validate(project)["errors"]

def test_duplicate_rule(project):
    p = project / "sdd/specs/domains/task-management/spec.md"
    p.write_text(p.read_text() + "\n- TASK-BR-001 duplicate\n")
    assert any("Duplicate rule" in e for e in validator.validate(project)["errors"])

def test_invalid_state(project):
    p = project / "sdd/changes/active/CHG-20261202-001/change.json"
    mutate(p, lambda c: c.update(status="done"))
    assert any("Invalid lifecycle" in e for e in validator.validate(project)["errors"])

def test_missing_baseline(project):
    p = project / "sdd/changes/active/CHG-20261202-001/change.json"
    mutate(p, lambda c: c.update(baseline="missing"))
    assert any("Missing or unsafe path" in e for e in validator.validate(project)["errors"])

def test_active_rule_conflict(project):
    p = project / "sdd/changes/active"
    shutil.copytree(p / "CHG-20261202-001", p / "CHG-20261202-002")
    mutate(p / "CHG-20261202-002/change.json", lambda c: c.update(id="CHG-20261202-002"))
    assert any("Overlapping active rule" in e for e in validator.validate(project)["errors"])

def test_unsupported_verified(project):
    p = project / "sdd/changes/active/CHG-20261202-001/change.json"
    mutate(p, lambda c: c.update(status="verified", verification="PASS"))
    assert any("Unsupported verified status" in e for e in validator.validate(project)["errors"])
