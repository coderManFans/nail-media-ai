"""构建 manifest.json（版本 + 逐文件 sha256 + 聚合哈希）。

Skill 是被加载的静态资源，只有本脚本会写 manifest；加载器只读校验。
用法：python scripts/build_manifest.py [--check]
"""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IGNORED = {"manifest.json"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def version():
    head = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    match = re.search(r"^version:\s*(\S+)$", head, re.MULTILINE)
    if not match:
        raise SystemExit("SKILL.md frontmatter 缺少 version")
    return match.group(1)


def collect():
    files = {}
    for path in sorted(ROOT.rglob("*")):
        if path.is_dir() or path.name in IGNORED or path.name == "__pycache__":
            continue
        if "__pycache__" in path.parts:
            continue
        files[path.relative_to(ROOT).as_posix()] = digest(path)
    return files


def aggregate(files):
    payload = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def build():
    files = collect()
    return {"name": "nail-image-recognition", "version": version(),
            "hash": aggregate(files), "files": files}


def main(argv):
    manifest_path = ROOT / "manifest.json"
    payload = build()
    if "--check" in argv:
        current = json.loads(manifest_path.read_text(encoding="utf-8"))
        if current != payload:
            print("manifest 与包内容不一致，请重新构建", file=sys.stderr)
            return 1
        print(json.dumps({"version": payload["version"], "hash": payload["hash"], "ok": True}))
        return 0
    manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
    print(json.dumps({"version": payload["version"], "hash": payload["hash"], "files": len(payload["files"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
