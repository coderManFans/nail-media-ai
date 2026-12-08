import importlib.util
from pathlib import Path
import subprocess
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
def load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/"sdd/scripts"/(name+".py"))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

@pytest.mark.parametrize("markup",["<pre>{{report}}</pre>",'<el-table-column prop="payload"/>',"{{row.log}}"])
def test_ui_scan_detects_raw_data(tmp_path,markup):
    folder=tmp_path/"frontend/src"
    folder.mkdir(parents=True)
    (folder/"Test.vue").write_text("<template>"+markup+"</template>")
    assert load("ui_validate").scan(tmp_path)

def test_ui_scan_allows_explicit_log_exception(tmp_path):
    folder=tmp_path/"frontend/src"
    folder.mkdir(parents=True)
    (folder/"Test.vue").write_text("<template><!-- sdd-ui-exception: technical-log --><pre>log</pre></template>")
    assert not load("ui_validate").scan(tmp_path)

def test_evidence_rejects_repository_output(tmp_path):
    with pytest.raises(ValueError):
        load("evidence").verify(tmp_path,tmp_path/"evidence")

def test_evidence_rejects_dirty_checkout(tmp_path):
    root=tmp_path/"repo"
    root.mkdir()
    subprocess.run(["git","init","-q",str(root)],check=True)
    subprocess.run(["git","-C",str(root),"-c","user.name=Test","-c","user.email=test@example.org","commit","--allow-empty","-qm","initial"],check=True)
    (root/"dirty").write_text("changed")
    with pytest.raises(ValueError,match="clean checkout"):
        load("evidence").verify(root,tmp_path/"evidence")
