"""Conservative failure classification; unknown errors require operator review."""
import errno
import re

RULES = {
    "network": ("网络连接异常", "检查网络连接，系统将有限重试。", True),
    "server": ("平台服务暂不可用", "等待平台恢复后重试。", True),
    "rate_limit": ("平台限流", "等待平台允许再次请求后手动重试。", False),
    "login": ("需要登录", "重新登录平台后手动执行任务。", False),
    "permission": ("权限不足", "检查平台授权或本地文件权限，不要重复请求。", False),
    "verification": ("需要安全验证", "在平台正常完成验证后手动执行。", False),
    "configuration": ("配置错误", "检查任务参数、导入路径和依赖。", False),
    "daily_cap": ("今天采集次数已达上限",
                  "每个平台每天有采集次数上限，避免账号被平台标记；明天再执行。", True),
    "cooldown": ("距上次采集太近，已暂停",
                 "为避免平台风控，同一平台两次采集之间需要间隔一段时间；过一会儿再执行。", True),
    "image_invalid": ("个别图片无法下载或解析",
                      "本次跳过这些图片，其余素材已入库；需要补齐可重新执行采集。", True),
    "disk": ("磁盘空间不足", "释放磁盘空间后手动执行。", False),
    "unknown": ("原因待确认", "检查本地日志和平台状态后手动执行。", False),
}

def classify(error):
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return "disk"
    if isinstance(error, str) and error in RULES:
        return error
    value = (type(error).__name__ + " " + str(error)).lower()
    if isinstance(error, str) and error == "image_invalid":
        return "image_invalid"
    if re.search(r"captcha|verification required|验证码|安全验证", value):
        return "verification"
    if re.search(r"\b401\b|login required|sign in|not logged in|login expired|未登录|登录失效", value):
        return "login"
    if re.search(r"\b403\b|permissionerror|permission denied|forbidden|unauthorized", value):
        return "permission"
    if re.search(r"\b429\b|rate.limit|too many requests", value):
        return "rate_limit"
    if re.search(r"no space left|disk full", value):
        return "disk"
    if re.search(r"missing_input|missing_mediacrawler|filenotfounderror|modulenotfounderror|importerror|valueerror|jsondecodeerror", value):
        return "configuration"
    if re.search(r"\b(502|503|504)\b", value):
        return "server"
    if re.search(r"timeout|connectionerror|connecterror|connectionreset|networkerror|temporary failure in name resolution|gaierror|readerror", value):
        return "network"
    return "unknown"

def diagnose(report):
    codes = []
    for key in ("errors", "failed", "rejected"):
        entries = report.get(key, [])
        if isinstance(entries, list):
            for item in entries:
                if isinstance(item, dict):
                    code = item.get("failure_code")
                    codes.append(code if code in RULES else classify(item.get("error", "")))
                else:
                    codes.append(classify(item))
    if not codes:
        codes = ["unknown"]
    codes = list(dict.fromkeys(codes))
    return [{"code": c, "message": RULES[c][0], "action": RULES[c][1],
             "retryable": RULES[c][2]} for c in codes]
