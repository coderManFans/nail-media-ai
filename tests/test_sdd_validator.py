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
