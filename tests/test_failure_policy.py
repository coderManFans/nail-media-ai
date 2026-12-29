import errno
import pytest
from nail_media.common.failure_policy import classify, diagnose

@pytest.mark.parametrize("error,code",[
    (TimeoutError(),"network"),("HTTP 503","server"),("HTTP 401","login"),
    ("HTTP 403","permission"),("HTTP 429","rate_limit"),("captcha","verification"),
    ("missing_input","configuration"),(OSError(errno.ENOSPC,"disk"),"disk"),
    ("DownloadError","unknown"),("network","network"),
])
def test_classification(error,code):
    assert classify(error)==code

def test_mixed_failures_require_operator():
    rows=diagnose({"errors":["network"],"failed":[{"failure_code":"login"}]})
    assert not all(r["retryable"] for r in rows)
    assert {r["code"] for r in rows}=={"network","login"}

def test_unknown_is_not_retried():
    assert not diagnose({"status":"partial"})[0]["retryable"]
