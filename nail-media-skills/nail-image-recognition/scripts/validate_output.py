"""薄封装：调用业务校验器，避免在 Skill 内复制规则逻辑。

用法：python scripts/validate_output.py output.json [--content-type finished]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from nail_media.model.recognition_schema import RecognitionOutput  # noqa: E402
from nail_media.tool.vision.recognition_validator import validate  # noqa: E402


def main(argv):
    if not argv:
        print("usage: validate_output.py <output.json> [--content-type finished]", file=sys.stderr)
        return 2
    content_type = None
    if "--content-type" in argv:
        content_type = argv[argv.index("--content-type") + 1]
    payload = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    issues = validate(RecognitionOutput.model_validate(payload), content_type=content_type)
    print(json.dumps({"issues": issues, "ok": not issues}, ensure_ascii=False))
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
