from sdd.scripts.ui_validate import scan

def test_raw_payload_detected(tmp_path):
    src=tmp_path/"frontend/src"
    src.mkdir(parents=True)
    (src/"Bad.vue").write_text('<template><el-table-column prop="payload"/></template>')
    assert len(scan(tmp_path))==1

def test_structured_display(tmp_path):
    src=tmp_path/"frontend/src"
    src.mkdir(parents=True)
    (src/"Good.vue").write_text('<template><el-table-column prop="images"/></template>')
    assert scan(tmp_path)==[]
