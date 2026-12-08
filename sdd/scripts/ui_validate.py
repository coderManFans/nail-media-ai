"""Advisory scan of potential raw business data rendering."""
import re
from pathlib import Path

def scan(root):
    findings=[]
    for path in sorted((Path(root)/"frontend/src").rglob("*.vue")):
        source=path.read_text(encoding="utf-8")
        template=source.split("<template>",1)[-1]
        for match in re.finditer(r"<pre\b|JSON\.stringify\s*\(|prop=[\"'](?:payload|log)[\"']|\{\{[^}]*\.(?:payload|log)\s*\}\}",template):
            if match.group()=="<pre" and template[max(0,match.start()-80):match.start()].rstrip().endswith("<!-- sdd-ui-exception: technical-log -->"):
                continue
            findings.append(f"{path.relative_to(root)}: {match.group()}")
    return findings

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--strict",action="store_true")
    args=parser.parse_args()
    findings=scan(Path(__file__).resolve().parents[2])
    for finding in findings:
        print(finding)
    print(f"UI findings: {len(findings)}")
    raise SystemExit(int(args.strict and bool(findings)))
