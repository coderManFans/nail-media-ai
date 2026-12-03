import importlib.util
import subprocess
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sdd_evidence", ROOT / "sdd/scripts/evidence.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)

@pytest.mark.parametrize("codes,expected", [([0,0],"PASS"),([1,0],"FAIL"),([0,2],"FAIL")])
def test_evidence(tmp_path, monkeypatch, codes, expected):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(ev.subprocess, "check_output", lambda args, **kw: "a"*40 if "rev-parse" in args else "")
    values = iter(codes)
    monkeypatch.setattr(ev.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, next(values)))
    result = ev.verify(root, tmp_path / "output")
    assert result["status"] == expected
    assert (tmp_path / "output/evidence.json").exists()
    assert set(result["steps"]) == {"pytest","frontend-build"}

def test_dirty_checkout(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(ev.subprocess, "check_output", lambda args, **kw: "dirty")
    with pytest.raises(ValueError, match="clean checkout"):
        ev.verify(root, tmp_path / "output")

def test_output_inside_repo(tmp_path):
    with pytest.raises(ValueError, match="outside"):
        ev.verify(tmp_path, tmp_path / "output")
