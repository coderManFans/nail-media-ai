import json,sys
from pathlib import Path
from nail_media.tool.vision.recognition_validator import validate
schema=json.loads((Path(__file__).resolve().parents[1]/'schemas/output.schema.json').read_text())
issues=validate(json.loads(Path(sys.argv[1]).read_text()),schema)
print(json.dumps(issues,ensure_ascii=False));sys.exit(bool(issues))
