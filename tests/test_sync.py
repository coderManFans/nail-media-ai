import pytest
from nail_media.service.archive.sync import sync

def test_requires_confirmation(tmp_path):
    with pytest.raises(PermissionError):
        sync(tmp_path/"catalog.sqlite3",tmp_path)

def test_rejects_unexpected_remote(tmp_path,monkeypatch):
    """仓库不对就在最前面停下：既不 pull 也不 push。"""
    calls=[]
    def git(args,**kwargs):
        calls.append(args)
        if list(args[3:]) == ["rev-parse","--show-toplevel"]:
            return str(tmp_path)
        return "https://example.org/other.git"
    monkeypatch.setattr("nail_media.service.archive.guard.subprocess.check_output",git)
    with pytest.raises(ValueError,match="Unexpected archive repository"):
        sync(tmp_path/"catalog.sqlite3",tmp_path,confirmed=True)
    assert [list(c[3:]) for c in calls] == [["rev-parse","--show-toplevel"],
                                            ["remote","get-url","origin"]]
