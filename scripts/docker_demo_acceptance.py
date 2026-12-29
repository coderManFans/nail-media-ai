#!/usr/bin/env python3
"""D06 Docker 演示验收脚本（仅标准库）：对已启动的 demo 栈执行端到端检查。

用法（先在项目根执行 docker compose --profile demo up -d --build）：
  python3 scripts/docker_demo_acceptance.py [--base http://localhost:18080] [--restart]

检查项：健康检查、首次演示数据、AI 能力状态、图片导入与去重、AI 标签（在线时）、
人工审核、条件/文字/语义检索、演示模式隔离、可选重启后数据保留。
每步打印 PASS / SKIP / FAIL 与关键数值，任一 FAIL 退出码 1。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

REVIEW_PAYLOAD = {
    "is_nail_art": True, "image_quality": "high", "colors": ["酒红色"], "styles": ["法式"],
    "nail_shape": "圆甲", "nail_length": "短甲", "decorations": [], "finish": [],
    "scenes": [], "seasons": [], "visual_evidence": "两只手指展示酒红色法式美甲",
    "inference_evidence": "", "description": "手指展示完成的酒红色法式美甲",
    "confidence": 0.9, "inference_confidence": 0, "content_type": "finished",
    "nail_part": "hand", "design_visibility": "clear", "style_evidence": {"法式": "指尖边线"},
}


class Checker:
    def __init__(self, base: str, compose: list[str]):
        self.base = base.rstrip("/")
        self.origin = self.base          # 写保护 Origin 与访问地址保持一致
        self.compose = compose
        self.failures: list[str] = []

    def record(self, name: str, ok: bool | None, detail: str) -> None:
        label = "SKIP" if ok is None else ("PASS" if ok else "FAIL")
        print(f"[{label}] {name}: {detail}", flush=True)
        if ok is False:
            self.failures.append(name)

    def request(self, method: str, path: str, body=None, *, origin: bool = True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if origin:
            headers["Origin"] = self.origin
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw.strip() else None)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, raw

    def run_compose(self, *args: str) -> str:
        result = subprocess.run([*self.compose, *args], capture_output=True, text=True)
        if result.returncode != 0:
            print(result.stdout, result.stderr, file=sys.stderr)
        return result.stdout

    def wait_health(self, timeout: float = 120.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                status, body = self.request("GET", "/api/health", origin=False)
                if status == 200 and isinstance(body, dict) and body.get("ready"):
                    return True
            except Exception:
                pass
            time.sleep(2)
        return False

    def wait_job(self, timeout: float = 1800.0):
        deadline = time.time() + timeout
        last = {}
        while time.time() < deadline:
            _, last = self.request("GET", "/api/jobs", origin=False)
            if isinstance(last, dict) and last.get("state") not in ("running", "cancelling"):
                return last
            time.sleep(5)
        return last


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://localhost:18080")
    parser.add_argument("--compose", default="docker compose --profile demo")
    parser.add_argument("--restart", action="store_true", help="执行 compose restart 并校验重启后数据保留")
    args = parser.parse_args()
    check = Checker(args.base, args.compose.split())

    # 1. 健康检查与首次演示数据
    healthy = check.wait_health()
    check.record("D06-1 健康检查", healthy, "GET /api/health ready=true" if healthy else "等待 /api/health 超时")
    status, stats = check.request("GET", "/api/statistics", origin=False)
    first = isinstance(stats, dict) and stats.get("crawler_assets", 0) >= 6 and stats.get("image_clusters", 0) >= 6
    check.record("D06-1 首次启动演示数据", first, f"crawler_assets={stats.get('crawler_assets') if isinstance(stats, dict) else stats}")

    # 2. AI 能力状态
    _, ai = check.request("GET", "/api/ai/status", origin=False)
    online = isinstance(ai, dict) and ai.get("mode") == "online"
    check.record("D03 AI 能力状态", isinstance(ai, dict) and "capabilities" in ai,
                 f"mode={ai.get('mode')} tagging_model={ai['ollama']['tagging_model']} "
                 f"tagging_ready={ai['ollama']['tagging_ready']} semantic_search={ai['capabilities']['semantic_search']} "
                 f"notice={ai.get('notice')}")
    providers = ai.get("providers", {}) if isinstance(ai, dict) else {}
    check.record("D07 跨平台视觉 Provider",
                 providers.get("ocr") == "rapidocr" and providers.get("face") == "opencv_yunet"
                 and ai.get("capabilities", {}).get("ocr_text") is True
                 and ai.get("capabilities", {}).get("face_detection") is True,
                 f"ocr={providers.get('ocr')} face={providers.get('face')} "
                 f"ollama_url={ai.get('ollama', {}).get('url')}")

    # 3. 图片导入与去重（demo/seed/import-sample：1 新增 / 1 精确重复 / 1 近似重复）
    out = check.run_compose("exec", "-T", "api", "python", "-m", "nail_media.service.demo.seed",
                            "--root", "/app/runtime/media-library",
                            "--import-dir", "/app/demo/seed/import-sample")
    try:
        imported = json.loads(out)
        counts = (imported["import"]["imported"], imported["import"]["duplicates"], imported["import"]["near_duplicates"])
        check.record("D06-3 图片导入与去重", counts == (1, 1, 1), f"(新增, 精确重复, 近似重复)={counts}")
    except (ValueError, KeyError, TypeError):
        check.record("D06-3 图片导入与去重", False, "导入命令输出无法解析")

    # 4. AI 标签（Ollama 在线时真实推理）
    if online:
        status, _ = check.request("POST", "/api/jobs", {"kind": "tags", "limit": 20})
        if status not in (200, 202):
            check.record("D06-4 AI 标签", False, f"启动打标任务失败 HTTP {status}")
        else:
            finish = check.wait_job()
            _, stats = check.request("GET", "/api/statistics", origin=False)
            tagged = isinstance(stats, dict) and stats.get("image_tags", 0) > 0
            check.record("D06-4 AI 标签（真实推理）", tagged,
                         f"image_tags={stats.get('image_tags') if isinstance(stats, dict) else stats} job={finish.get('state')}")
    else:
        check.record("D06-4 AI 标签", None, "Ollama 离线：按 D03 明确标识离线演示，跳过真实推理解码")

    # 5. 人工审核
    _, listing = check.request("GET", "/api/assets?limit=24", origin=False)
    items = listing.get("items", []) if isinstance(listing, dict) else []
    if not items:
        check.record("D06-5 人工审核", False, "素材列表为空")
        review_sha = None
    else:
        review_sha = items[0]["image_sha"]
        status, body = check.request("PUT", f"/api/assets/{review_sha}/review", REVIEW_PAYLOAD)
        ok = status == 200 and isinstance(body, dict) and body.get("colors") == ["酒红色"]
        check.record("D06-5 人工审核", ok, f"sha={review_sha[:12]} HTTP {status}")
        code, denied = check.request("PUT", f"/api/assets/{review_sha}/review", REVIEW_PAYLOAD, origin=False)
        check.record("D01 写保护 Origin 校验", code == 403, f"无 Origin 写入 HTTP {code}")

    # 6. 检索：人工标签条件 + 语义（能力可用时先建向量索引）
    if review_sha:
        _, found = check.request("GET", "/api/search?" + urllib.parse.urlencode({"color": "酒红色"}), origin=False)
        hits = [item["image_sha"] for item in found] if isinstance(found, list) else []
        check.record("D06-6 条件检索（人工标签）", review_sha in hits, f"命中 {len(hits)} 条")
        code, body = check.request("GET", "/api/search?" + urllib.parse.urlencode({"text": "圣诞"}), origin=False)
        check.record("D06-6 图片文字检索", code == 200,
                     f"HTTP {code} 命中 {len(body) if isinstance(body, list) else 0} 条（OCR 引擎 {providers.get('ocr')}）")
    semantic_ready = bool(ai.get("capabilities", {}).get("semantic_search")) if isinstance(ai, dict) else False
    if semantic_ready:
        status, _ = check.request("POST", "/api/jobs", {"kind": "index", "limit": 20})
        if status in (200, 202):
            finish = check.wait_job()
            code, body = check.request("GET", "/api/search?" + urllib.parse.urlencode({"q": "美甲"}), origin=False)
            check.record("D06-6 语义检索", code == 200, f"HTTP {code} 命中 {len(body) if isinstance(body, list) else 0} 条 job={finish.get('state')}")
        else:
            check.record("D06-6 语义检索", False, f"启动向量索引任务失败 HTTP {status}")
    else:
        code, body = check.request("GET", "/api/search?" + urllib.parse.urlencode({"q": "美甲"}), origin=False)
        detail = body.get("detail", "") if isinstance(body, dict) else str(body)
        check.record("D06-6 语义检索", None, f"模型不可用（HTTP {code}：{detail}）")

    # 7. 演示模式隔离：仅云端写入/互动同步被隔离；采集配置与任务可用
    blocked = [
        ("COS 上传", check.request("POST", "/api/cloud/upload", {"dry_run": False, "confirm_authorized": True, "limit": 1})),
        ("云端互动同步", check.request("POST", "/api/interactions/sync", {"dry_run": True})),
    ]
    isolation = all(code == 403 and "演示模式" in str(body) for _, (code, body) in blocked)
    _, tasks = check.request("GET", "/api/collection", origin=False)
    editable = [{"id": t["id"], "keyword": t["keyword"], "limit": t["limit"],
                 "interval_hours": t["interval_hours"], "enabled": t["enabled"]}
                for t in (tasks if isinstance(tasks, list) else [])]
    save_code, save_body = check.request("PUT", "/api/collection", editable)
    collection_ok = save_code == 200 and not (isinstance(save_body, dict) and "演示模式" in str(save_body))
    check.record("D04 运行隔离（COS/云同步 403，采集配置可用）", isolation and collection_ok,
                 "; ".join(f"{name}=HTTP {code}" for name, (code, _body) in blocked)
                 + f"; PUT /api/collection=HTTP {save_code}")

    # 8. 关闭重启数据不丢
    if args.restart:
        check.run_compose("restart")
        recovered = check.wait_health(180)
        _, stats2 = check.request("GET", "/api/statistics", origin=False)
        _, manual = check.request("GET", "/api/assets?state=manual", origin=False)
        kept = (recovered and isinstance(stats2, dict) and stats2.get("crawler_assets", 0) >= 7
                and isinstance(manual, dict) and manual.get("total", 0) >= 1)
        check.record("D06-2 关闭重启数据不丢", kept,
                     f"crawler_assets={stats2.get('crawler_assets') if isinstance(stats2, dict) else stats2} "
                     f"manual={manual.get('total') if isinstance(manual, dict) else manual}")
    else:
        check.record("D06-2 关闭重启数据不丢", None, "未加 --restart（真实验收需执行）")

    print("-" * 60)
    if check.failures:
        print(f"验收失败项：{', '.join(check.failures)}")
        return 1
    print("验收脚本执行完成：无失败项")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
