"""TikTok 关键词搜索：不签名、只读渲染结果，风控信号即停。

用假浏览器验证协议，不联网跑真平台（真实运行放在 evidence 里单独记录）。
"""
import random

import pytest

from nail_media.tool.tiktok import tiktok_browser, tiktok_login


class FakePage:
    def __init__(self, pages, text="", url=""):
        self.pages = list(pages)          # 每次滚动后看到的 HTML
        self.text = text
        self.url = url
        self.scrolls = 0
        self.goto_url = None
        self.mouse = self

    def goto(self, url, **kwargs):
        self.goto_url = url

    def inner_text(self, selector):
        return self.text

    def content(self):
        return self.pages[min(self.scrolls, len(self.pages) - 1)]

    def evaluate(self, script):
        self.scrolls += 1

    def wheel(self, x, y):
        pass

    def close(self):
        pass


class FakeContext:
    def __init__(self, cookies=None):
        self._cookies = cookies or []

    def cookies(self):
        return self._cookies

    def close(self):
        pass


def video_html(ids):
    return "".join(f'<a href="/@user{n}/video/{pid}">x</a>' for n, pid in enumerate(ids))


def test_search_url_encodes_the_keyword():
    assert tiktok_browser.search_url("nail art") == "https://www.tiktok.com/search?q=nail%20art"


def test_extracts_and_dedupes_video_ids():
    html = video_html(["7106594312292453675", "7106594312292453675"]) + \
        '<a href="/@u/video/7106594312292453676">y</a>' + '<a href="/terms">no</a>'
    assert tiktok_browser.extract_video_ids(html) == ["7106594312292453675", "7106594312292453676"]


def test_rows_are_ready_for_the_download_pipeline():
    rows = tiktok_browser.rows("nail art", ["7106594312292453675"])
    assert rows == [{"platform": "tiktok", "platform_id": "7106594312292453675",
                     "keyword": "nail art",
                     "url": "https://www.tiktok.com/@_/video/7106594312292453675"}]


def test_search_collects_up_to_the_limit_with_human_pacing():
    first, second = "7106594312292453675", "7106594312292453676"
    third = "7106594312292453677"
    page = FakePage([video_html([first]), video_html([first, second]), video_html([first, second, third])])
    sleeps = []
    result = tiktok_browser.search("nail art", 3, launcher=lambda p, h: (None, FakeContext(), page),
                                   sleep=sleeps.append, rng=random.Random(1))
    assert result["status"] == "ok" and result["found"] == 3
    assert result["links"] == [first, second, third]
    assert page.scrolls == 2            # 收集够条数就停，不多滚
    assert page.goto_url.endswith("q=nail%20art")
    # 首屏等待 + 每次滚动间隔，都是随机值，不是固定节拍
    assert len(sleeps) >= 2 and all(0.5 < value < 3.1 for value in sleeps)


def test_login_wall_is_reported_not_treated_as_empty():
    page = FakePage([""], text="Log in to search for popular content")
    result = tiktok_browser.search("nail art", 5, launcher=lambda p, h: (None, FakeContext(), page),
                                   sleep=lambda s: None, rng=random.Random(1))
    assert result["status"] == "login_required" and result["found"] == 0


def test_captcha_stops_the_crawl_immediately():
    page = FakePage([video_html(["7106594312292453675"])], text="Please verify to continue")
    result = tiktok_browser.search("nail art", 5, launcher=lambda p, h: (None, FakeContext(), page),
                                   sleep=lambda s: None, rng=random.Random(1))
    assert result["status"] == "risk_control" and page.scrolls == 0


def test_captcha_after_scrolling_keeps_what_was_already_found():
    page = FakePage([video_html(["7106594312292453675"])])
    result = tiktok_browser.search("nail art", 9, launcher=lambda p, h: (None, FakeContext(), page),
                                   sleep=lambda s: None, rng=random.Random(1), max_scrolls=3)
    assert result["status"] == "ok" and result["found"] == 1


def test_no_results_is_empty_not_success():
    page = FakePage([""], text="No results found for your search. " + "x" * 500)
    result = tiktok_browser.search("nail art", 5, launcher=lambda p, h: (None, FakeContext(), page),
                                   sleep=lambda s: None, rng=random.Random(1), max_scrolls=2)
    assert result["status"] == "empty" and result["links"] == []


def test_shell_page_is_never_reported_as_a_normal_empty_result():
    """实测：未登录时 TikTok 只返回导航标签（27 个字符），没有结果也没有登录墙。"""
    page = FakePage([""], text="Top | Users | Videos | LIVE | Photo")
    result = tiktok_browser.search("nail art", 5, launcher=lambda p, h: (None, FakeContext(), page),
                                   sleep=lambda s: None, rng=random.Random(1), max_scrolls=1)
    assert result["status"] == "unrendered" and result["found"] == 0
    assert "没有渲染" in result["detail"]


@pytest.mark.parametrize("keyword,limit", [("", 5), ("  ", 5), ("nail", 0), ("nail", 21)])
def test_invalid_input_is_rejected(keyword, limit):
    with pytest.raises(ValueError):
        tiktok_browser.search(keyword, limit, launcher=lambda p, h: (None, None, None))


def test_browser_is_always_closed_even_when_scrolling_raises():
    class Broken(FakePage):
        def evaluate(self, script):
            raise RuntimeError("browser died")

    page = Broken([""])
    closed = []
    context = FakeContext()
    context.close = lambda: closed.append(True)      # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        tiktok_browser.search("nail art", 5, launcher=lambda p, h: (None, context, page),
                              sleep=lambda s: None, rng=random.Random(1))
    assert closed == [True]


def test_login_waiting_detects_the_session_cookie_by_name_only():
    context = FakeContext([{"name": "ttwid", "value": "x"}])
    assert tiktok_login.logged_in(context) is False
    context._cookies.append({"name": "sessionid", "value": "secret"})
    assert tiktok_login.logged_in(context) is True
    context._cookies.append({"name": "sessionid_ss", "value": ""})
    assert tiktok_login.logged_in(FakeContext([{"name": "sessionid_ss", "value": ""}])) is False


def test_login_returns_success_as_soon_as_the_cookie_appears():
    context = FakeContext()
    page = FakePage([""])
    ticks = {"n": 0}

    def now():
        ticks["n"] += 1
        return ticks["n"]

    def sleep(_):
        context._cookies.append({"name": "sessionid", "value": "secret"})

    result = tiktok_login.login("/tmp/profile", launcher=lambda p, h: (None, context, page),
                                sleep=sleep, now=now, timeout=10)
    assert result["status"] == "success" and page.goto_url.endswith("/login")


def test_login_can_be_cancelled():
    result = tiktok_login.login("/tmp/profile",
                                launcher=lambda p, h: (None, FakeContext(), FakePage([""])),
                                sleep=lambda s: None, now=lambda: 0, should_stop=lambda: True)
    assert result["status"] == "cancelled"
