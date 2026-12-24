"""前端工具链版本固定：锁文件要真能用 `npm ci` 装出同一套依赖。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "frontend"


def test_nvmrc_matches_the_docker_base_image():
    nvmrc = (ROOT / ".nvmrc").read_text(encoding="utf-8").strip()
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert nvmrc == "22"
    assert f"node:{nvmrc}-alpine" in dockerfile


def test_engines_declares_the_supported_node_range():
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert package["engines"]["node"] == ">=22.0.0"


def test_lockfile_is_present_and_committed_ready():
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["lockfileVersion"] >= 3
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    deps = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
    recorded = lock["packages"][""]
    for name, version in deps.items():
        assert recorded["dependencies"].get(name, recorded["devDependencies"].get(name)) == version
        assert f"node_modules/{name}" in lock["packages"]
