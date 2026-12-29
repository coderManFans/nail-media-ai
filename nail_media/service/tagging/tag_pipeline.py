import argparse
import json
import sqlite3
from pathlib import Path
from nail_media.tool.llm.ollama_client import analyze, verify_process
from nail_media.model.video_assets import sha256_file
from nail_media.model.tag_schema import TagsV2 as Tags, apply_content_correction, fill_missing_style_evidence
from pydantic import ValidationError

from nail_media.service.tagging.tag_router import route
from nail_media.tool.vision import ocr as ocr_tool
from nail_media.tool.vision import face as face_tool
import time

VERSION = "v2"

def run(root, *, model="qwen2.5vl:7b", limit=5, retry_failed=False, analyzer=analyze, fallback=None,
        representatives_only=False, force=False, strategy="v2", recognition_service=None,
        ocr_recognizer=ocr_tool.recognize, process_verifier=None, shas=None,
        face_detector=None):
    """打标主链路。

    `strategy`：
    - `v2`（默认）：完全保持原有行为，不产生任何 V3 数据；
    - `v3`：在 V2 打标之后追加一次甲型/甲长识别，只在结论明确时回写这两个字段；
      每次识别都会追加 `recognition_runs`，没把握的结果进入「甲型甲长复核」队列。
    """
    if strategy not in ("v2", "v3"):
        raise ValueError("Invalid strategy")
    if not 1 <= limit <= 1000:
        raise ValueError("Invalid limit")
    root = Path(root).resolve()
    path = root / "catalog.sqlite3"
    if not path.is_file():
        raise FileNotFoundError(path)
    started = time.monotonic()
    version = VERSION + ":routed:" + fallback if fallback else VERSION
    report = {"processed":0,"success":0,"review":0,"failed":0,"errors":[]}
    if strategy == "v3":
        report["v3"] = {"runs":0,"applied":0,"review":0,"fields":{"nail_shape":0,"nail_length":0},"skipped":{}}
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS image_tags (
            image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(image_sha,model,version))""")
        if representatives_only and not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='image_clusters'").fetchone():
            raise ValueError("Run cluster_pipeline first")
        representative_filter = " AND EXISTS (SELECT 1 FROM image_clusters c WHERE c.representative_sha=a.sha256)" if representatives_only else ""
        condition = "1=1" if force else "(t.image_sha IS NULL OR (? AND t.status='failed'))"
        params = (model, version, limit) if force else (model, version, int(retry_failed), limit)
        sha_filter = ""
        if shas:
            wanted = sorted({str(s).lower() for s in shas if s})
            if not wanted:
                raise ValueError("Invalid sha list")
            sha_filter = " AND (a.sha256 IN (" + ",".join("?" for _ in wanted) + "))"
            base_params = [model, version] + ([] if force else [int(retry_failed)])
            params = tuple(base_params + wanted + [limit])
        rows = db.execute("""SELECT a.sha256,a.payload FROM crawler_assets a
            LEFT JOIN image_tags t ON t.image_sha=a.sha256 AND t.model=? AND t.version=?
            WHERE """ + condition + representative_filter + sha_filter + " ORDER BY a.sha256 LIMIT ?", params).fetchall()
        for sha,payload in rows:
            report["processed"] += 1
            try:
                filename = Path(json.loads(payload)["path"]).name
                image = root / "images" / filename
                if image.is_symlink() or sha256_file(image) != sha:
                    raise ValueError("Image integrity mismatch")
                if fallback:
                    status,result = route(image,model,fallback,analyzer)
                    if status == "failed":
                        report["errors"].append({"image_sha":sha,**result})
                else:
                    result = analyzer(image,model)
                    result = Tags.model_validate({k:v for k,v in result.items() if k!="need_review"}).result()
                    status = "review" if result["need_review"] else "success"
                # 人脸检测：跨平台 Provider 离线判断（macOS Vision / OpenCV YuNet），
                # 有人脸的素材不作为合格成品；不可用时不得当作"无人脸"，按未验证进入人工复核
                detector = face_detector
                if detector is None and analyzer is analyze and not fallback:
                    detector = face_tool.detect
                if detector is not None and isinstance(result, dict):
                    try:
                        face_outcome = detector(image) or {}
                        face_backend = face_outcome.get("backend") or face_tool.UNAVAILABLE
                        if face_backend != face_tool.UNAVAILABLE:
                            result["has_face"] = bool(face_outcome.get("has_face"))
                            result["has_face_source"] = face_backend
                            if result["has_face"]:
                                result["recommendation_eligible"] = False
                        else:
                            _mark_face_unverified(result)
                    except Exception as exc:
                        report.setdefault("face_errors", []).append(
                            {"error": type(exc).__name__})
                        if isinstance(result, dict):
                            _mark_face_unverified(result)
                # 主模型判 finished 时追加一次聚焦复核：只降级为 process，不反向升级
                verifier = process_verifier
                if verifier is None and analyzer is analyze and not fallback:
                    verifier = verify_process
                if (verifier is not None and isinstance(result, dict)
                        and result.get("content_type") == "finished"):
                    try:
                        verdict = verifier(image, model) or {}
                        if verdict.get("process") is True:
                            apply_content_correction(
                                result,
                                extra_evidence=" ".join([str(verdict.get("reason") or "")]
                                                        + [str(x) for x in verdict.get("objects") or []]),
                                force=True, source="process_verification")
                    except Exception as exc:
                        report.setdefault("verification_errors", []).append(
                            {"error": type(exc).__name__})
                        reasons = list(result.get("review_reasons") or [])
                        reasons.append("process_verification_unavailable")
                        result["review_reasons"] = reasons
                        result["need_review"] = True
                        result["recommendation_eligible"] = False
                _attach_text(result, image, ocr_recognizer, report)
                # 图片文字/视觉证据明确指向制作过程时，把误判的成品纠正为 process 并进入复核
                apply_content_correction(result)
                fill_missing_style_evidence(result)
                if status == "success" and isinstance(result, dict) and result.get("need_review"):
                    status = "review"
            except Exception as exc:
                status = "failed"
                result = {"error":type(exc).__name__}
                if isinstance(exc, ValidationError):
                    result["validation_errors"] = [{"loc":e["loc"],"type":e["type"]} for e in exc.errors(include_input=False,include_url=False,include_context=False)]
                report["errors"].append({"image_sha":sha,**result})
            with db:
                db.execute("""INSERT OR REPLACE INTO image_tags
                    (image_sha,model,version,status,payload) VALUES (?,?,?,?,?)""",
                    (sha,model,version,status,json.dumps(result,ensure_ascii=False)))
            report[status] += 1
            if strategy == "v3":
                _refine(recognition_service, path, root, sha, image, model, result, status, report)
    report["elapsed_seconds"] = round(time.monotonic()-started,3)
    return report

def _attach_text(result, image, recognizer, report):
    """图片文字：本地 OCR 兜底，失败不影响标签。

    `text_source` 明确标注来源，避免"没识别"被误读成"这张图没有文字"。
    """
    if not isinstance(result, dict):
        return
    try:
        outcome = recognizer(image) or {}
    except Exception as exc:
        report.setdefault("ocr_errors", []).append({"error": type(exc).__name__})
        result["text"], result["text_source"] = "", "unavailable"
        return
    result["text"] = str(outcome.get("text") or "")[:300]
    result["text_source"] = outcome.get("backend") or ocr_tool.UNAVAILABLE
    if result["text_source"] not in ocr_tool.AVAILABLE_BACKENDS:
        result["text_source"] = ocr_tool.UNAVAILABLE


def _mark_face_unverified(result: dict) -> None:
    """人脸检测不可用：不当作"无人脸"，记录来源并转人工复核（TAG-BR-006 / TAG-BR-008）。"""
    result["has_face_source"] = face_tool.UNAVAILABLE
    reasons = list(result.get("review_reasons") or [])
    if "face_verification_unavailable" not in reasons:
        reasons.append("face_verification_unavailable")
    result["review_reasons"] = reasons
    result["need_review"] = True
    result["recommendation_eligible"] = False


def _refine(recognition_service, db_path, root, sha, image, model, tags, status, report):
    """V3 附加步骤：失败不影响 V2 结果，只记录原因。"""
    stats = report["v3"]
    if status not in ("success", "review") or not isinstance(tags, dict):
        stats["skipped"]["v2_" + status] = stats["skipped"].get("v2_" + status, 0) + 1
        return
    if recognition_service is None:
        from nail_media.service.recognition.service import RecognitionService
        recognition_service = RecognitionService(runs=db_path)
    from nail_media.service.recognition.ingest import refine
    stats["runs"] += 1
    try:
        outcome = refine(recognition_service, db_path, sha, image, model=model,
                         content_type=tags.get("content_type"),
                         design_visibility=tags.get("design_visibility"))
    except Exception as exc:  # 识别链路的任何异常都不能影响已写入的 V2 标签
        stats["skipped"]["v3_error:" + type(exc).__name__] = stats["skipped"].get("v3_error:" + type(exc).__name__, 0) + 1
        report["errors"].append({"image_sha": sha, "v3_error": type(exc).__name__})
        return
    if outcome.applied:
        stats["applied"] += 1
        for field in outcome.applied_fields:
            stats["fields"][field] = stats["fields"].get(field, 0) + 1
    elif outcome.status != "success":
        stats["review"] += 1
    else:
        key = outcome.reason
        stats["skipped"][key] = stats["skipped"].get(key, 0) + 1


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path("runtime/media-library"))
    p.add_argument("--model",default="qwen2.5vl:7b")
    p.add_argument("--limit",type=int,default=5)
    p.add_argument("--retry-failed",action="store_true")
    p.add_argument("--fallback-model")
    p.add_argument("--representatives-only",action="store_true")
    p.add_argument("--force",action="store_true",help="重新识别已有标签（覆盖 image_tags，人工标签仍受保护）")
    p.add_argument("--strategy",choices=("v2","v3"),default="v2",help="v2（默认，原行为）或 v3（追加甲型/甲长识别）")
    p.add_argument("--sha",action="append",default=None,help="只处理指定 sha（可重复），常与 --force 搭配")
    # 生产锁：所有会写库的入口都必须能继承调用方的锁（TASK-BR-007 锁协议）
    p.add_argument("--lock-fd",type=int)
    a = p.parse_args()
    from nail_media.common.production_lock import production_lock
    with production_lock(a.root,a.lock_fd):
        report = run(a.root,model=a.model,limit=a.limit,retry_failed=a.retry_failed,
                     fallback=a.fallback_model,representatives_only=a.representatives_only,
                     force=a.force,strategy=a.strategy,shas=a.sha)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return int(bool(report["failed"]))

if __name__ == "__main__":
    raise SystemExit(main())
