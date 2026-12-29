"""N06 端到端真实推理探针（独立于 pytest）。

链路：Skill 提示词 → 本地 Ollama → 契约校验 → append-only 记录。
只写临时库副本，不触碰业务库；输出候选与问题码，不产生准确率结论。
"""
import json
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

from nail_media.repository.recognition_runs import RecognitionRuns
from nail_media.service.recognition.service import RecognitionService
from nail_media.tool.llm import recognition_client

DB = Path("runtime/media-library/catalog.sqlite3")


def sample(limit=3):
    db = sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True)
    rows = db.execute("""SELECT a.sha256, a.payload FROM crawler_assets a
                         JOIN image_tags t ON t.image_sha=a.sha256 AND t.version='v2'
                         WHERE json_extract(t.payload,'$.content_type')='finished'
                         ORDER BY a.sha256 LIMIT ?""", (limit,)).fetchall()
    return [(sha, json.loads(payload)) for sha, payload in rows]


def main():
    temp = Path(tempfile.mkdtemp(prefix="v3-probe-"))
    db_copy = temp / "catalog.sqlite3"
    shutil.copyfile(DB, db_copy)
    service = RecognitionService(recognition_client.analyze, RecognitionRuns(db_copy))
    results = []
    for sha, info in sample():
        started = time.time()
        result = service.run(sha, Path(info["path"]))
        results.append({"image_sha": sha, "status": result.status, "issues": result.issues,
                        "output": result.output, "seconds": round(time.time() - started, 1)})
    runs = RecognitionRuns(db_copy)
    print(json.dumps({"db_copy": str(db_copy), "results": results,
                      "persisted": len(runs.history(sha)) if results else 0}, ensure_ascii=False, indent=2))
    return runs


if __name__ == "__main__":
    main()
