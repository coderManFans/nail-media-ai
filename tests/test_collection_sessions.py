"""平台登录状态：只读检测 + 采集前置校验（不再依赖"授权确认框"）。"""
from nail_media.service.collection import sessions


def make_session(tmp_path, platform_dir, *, cookies=("web_session",), project="MediaCrawler"):
    """建一个带平台会话 cookie 的 profile（只写加密值，不写明文）。"""
    import sqlite3
    root = tmp_path / project / "browser_data" / platform_dir
    (root / "Default").mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(root / "Default" / "Cookies")
    con.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB)")
    for name in cookies:
        con.execute("INSERT INTO cookies VALUES (?,?,?,?)", (".example.com", name, "", b"enc"))
    con.commit()
    con.close()
    return root


def test_baidu_needs_no_login(tmp_path):
    state = sessions.status("baidu", tmp_path / "MediaCrawler")
    assert state["requires_login"] is False and state["logged_in"] is True


def test_xiaohongshu_requires_a_session_dir(tmp_path):
    project = tmp_path / "MediaCrawler"
    missing = sessions.status("xiaohongshu", project)
    assert missing["requires_login"] is True and missing["logged_in"] is False
    assert missing["session_present"] is False
    assert "登录" in missing["hint"]

    make_session(tmp_path, "xhs_user_data_dir")
    logged_in = sessions.status("xiaohongshu", project)
    assert logged_in["logged_in"] is True and logged_in["session_present"] is True
    assert logged_in["last_login"] is not None


def test_douyin_session_detection(tmp_path):
    project = tmp_path / "MediaCrawler"
    assert sessions.status("douyin", project)["logged_in"] is False
    make_session(tmp_path, "dy_user_data_dir", cookies=("sessionid",))
    assert sessions.status("douyin", project)["logged_in"] is True


def test_session_presence_is_reported_even_in_login_free_modes(tmp_path):
    project = tmp_path / "MediaCrawler"
    state = sessions.status("xiaohongshu", project, mode="import")
    assert state["requires_login"] is False and state["session_present"] is False
    make_session(tmp_path, "xhs_user_data_dir")
    state = sessions.status("xiaohongshu", project, mode="import")
    assert state["session_present"] is True and state["last_login"] is not None


def test_profile_directory_alone_is_not_a_login(tmp_path):
    """浏览器跑过一次就会留下 profile 目录和一堆无关 cookie，不能当成已登录。"""
    project = tmp_path / "MediaCrawler"
    make_session(tmp_path, "dy_user_data_dir", cookies=("__ac_nonce", "UIFID_TEMP"))
    state = sessions.status("douyin", project)
    assert state["session_present"] is False and state["logged_in"] is False
    assert state["session_verified"] is True


def test_empty_session_cookie_is_not_a_login(tmp_path):
    import sqlite3
    project = tmp_path / "MediaCrawler"
    root = make_session(tmp_path, "dy_user_data_dir", cookies=())
    con = sqlite3.connect(root / "Default" / "Cookies")
    con.execute("INSERT INTO cookies VALUES (?,?,?,?)", (".douyin.com", "sessionid", "", b""))
    con.commit()
    con.close()
    assert sessions.status("douyin", project)["session_present"] is False


def test_unreadable_cookie_db_is_reported_as_unverified(tmp_path):
    project = tmp_path / "MediaCrawler"
    root = tmp_path / "MediaCrawler" / "browser_data" / "xhs_user_data_dir" / "Default"
    root.mkdir(parents=True)
    (root / "Cookies").write_bytes(b"not a database")
    state = sessions.status("xiaohongshu", project)
    assert state["session_present"] is False and state["session_verified"] is False


def test_login_free_modes(tmp_path):
    project = tmp_path / "MediaCrawler"
    assert sessions.status("tiktok", project)["logged_in"] is False              # 实时搜索需登录
    assert sessions.status("tiktok", project, mode="link_list")["logged_in"] is True
    assert sessions.status("xiaohongshu", project, mode="import")["logged_in"] is True
    assert sessions.status("xiaohongshu", project, mode="live")["logged_in"] is False


def test_unknown_platform_is_reported_not_assumed(tmp_path):
    state = sessions.status("weibo", tmp_path / "MediaCrawler")
    assert state["known"] is False and state["requires_login"] is False


def test_require_login_raises_readable_permission_error(tmp_path):
    try:
        sessions.require_login("xiaohongshu", tmp_path / "MediaCrawler")
    except PermissionError as exc:
        assert "小红书" in str(exc) and "登录" in str(exc)
    else:
        raise AssertionError("未登录时必须拒绝采集")
    make_session(tmp_path, "xhs_user_data_dir")
    assert sessions.require_login("xiaohongshu", tmp_path / "MediaCrawler")["logged_in"] is True


def test_task_mode_inference(tmp_path):
    assert sessions.task_mode({"platform": "tiktok", "input": "../runtime/links.json"}) == "link_list"
    assert sessions.task_mode({"platform": "xiaohongshu", "input": "../../MediaCrawler/data/xhs"}) == "import"
    assert sessions.task_mode({"platform": "douyin", "specified_ids": ["1"], "project": "../../MediaCrawler"}) == "live"
    assert sessions.task_mode({"platform": "baidu", "keyword": "美甲"}) == "live"


def test_all_status_uses_the_mode_of_each_task(tmp_path):
    items = sessions.all_status(tmp_path / "MediaCrawler", [
        {"platform": "tiktok", "input": "../runtime/links.json"},
        {"platform": "xiaohongshu", "input": "../../MediaCrawler/data/xhs"},
        {"platform": "douyin", "specified_ids": ["1"], "project": "../../MediaCrawler"},
    ])
    by_platform = {item["platform"]: item for item in items}
    assert by_platform["tiktok"]["mode"] == "link_list" and by_platform["tiktok"]["logged_in"] is True
    assert by_platform["xiaohongshu"]["mode"] == "import" and by_platform["xiaohongshu"]["logged_in"] is True
    assert by_platform["douyin"]["mode"] == "live" and by_platform["douyin"]["logged_in"] is False


def test_nothing_sensitive_is_exposed(tmp_path):
    """状态里不得包含 Cookie 内容或路径之外的隐私字段。"""
    state = sessions.status("xiaohongshu", tmp_path / "MediaCrawler")
    assert set(state) <= {"platform", "label", "known", "requires_login", "logged_in",
                          "session_present", "session_verified", "login_required_for_live",
                          "mode", "checked_at",
                          "session_dir", "last_login", "hint"}
