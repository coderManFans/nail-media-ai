import json
import shutil
import subprocess
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture
def project(tmp_path):
    shutil.copytree(ROOT / "sdd", tmp_path / "sdd")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-qm", "base"], check=True)
    return tmp_path

def run(root, *args):
    import sys
    p = subprocess.run([sys.executable, str(ROOT / "sdd/cli.py"), "--root", str(root), *args], capture_output=True, text=True)
    return p.returncode, json.loads(p.stdout)

def test_status():
    code, data = run(ROOT, "status")
    assert code == 0
    assert any(c["status"] == "archived" for c in data["changes"])

def test_validate():
    code, data = run(ROOT, "validate")
    assert code == 0 and not data["errors"]

def test_new_change(project):
    args = ("new-change", "--id", "CHG-20261203-099", "--title", "test", "--domain", "collection")
    code, data = run(project, *args)
    assert code == 0 and data["verification"] == "NOT_RUN"
    folder = project / "sdd/changes/active/CHG-20261203-099"
    assert len(list(folder.iterdir())) == 6
    assert run(project, *args)[0] == 1

@pytest.mark.parametrize("identifier,domain,rule", [("../escape","collection",None),("CHG-20261203-099","missing",None),("CHG-20261203-099","collection","TASK-BR-001"),("CHG-20261203-099","task-management","TASK-BR-001")])
def test_reject_invalid_change(project, identifier, domain, rule):
    args = ["new-change","--id",identifier,"--title","test","--domain",domain]
    if rule:
        args += ["--rule",rule]
    assert run(project,*args)[0] == 1

def test_report():
    code, data = run(ROOT, "report")
    assert code == 0 and data["summary"]["total"] >= 2

def test_archive_unverified():
    code, data = run(ROOT, "archive", "--id", "CHG-20261202-001")
    assert code == 1 and not data["ready"]
