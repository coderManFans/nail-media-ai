"""生成离线关键点标注页（单文件 HTML，无需构建、不联网）。

用法：
    python -m nail_media.tool.vision.annotation_page --limit 40
    # 打开 evaluation/keypoint-annotation.html，按顺序点 甲根 → 微笑线 → 前缘
    # 点"导出 JSONL"下载文件，覆盖 evaluation/keypoint-annotations.jsonl

设计要点：
- 图片走本地后端 `http://127.0.0.1:8000/api/images/<sha>`，只读；
- 进度与已点的点保存在浏览器 localStorage，刷新不丢；
- 导出格式与 `keypoint_annotation.py` 完全一致，导出即可直接用于评测/训练。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

DEFAULT_ROOT = Path("runtime/media-library")
DEFAULT_OUT = Path("evaluation/keypoint-annotation.html")

TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>甲型/甲长关键点标注</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ margin: 0; font: 14px/1.5 system-ui, sans-serif; background: #f5f6f8; color: #25232f; }}
  header {{ display: flex; gap: 12px; align-items: center; padding: 12px 20px; background: #fff;
           border-bottom: 1px solid #e5e7eb; position: sticky; top: 0; z-index: 5; }}
  header h1 {{ font-size: 16px; margin: 0; }}
  .muted {{ color: #81798f; }}
  main {{ padding: 16px 20px 60px; }}
  .stage {{ position: relative; display: inline-block; background: #fff; border-radius: 10px;
            border: 1px solid #e5e7eb; overflow: hidden; cursor: crosshair; }}
  .stage img {{ display: block; max-width: min(1100px, 92vw); max-height: 68vh; }}
  .dot {{ position: absolute; width: 12px; height: 12px; border-radius: 50%; transform: translate(-50%, -50%);
          border: 2px solid #fff; box-shadow: 0 0 0 1px #00000055; pointer-events: none; }}
  .dot.cuticle {{ background: #2563eb; }}
  .dot.smile {{ background: #f59e0b; }}
  .dot.tip {{ background: #059669; }}
  .line {{ position: absolute; height: 2px; background: #00000033; transform-origin: 0 50%; pointer-events: none; }}
  button {{ font: inherit; padding: 6px 14px; border-radius: 6px; border: 1px solid #d6d3dd; background: #fff; cursor: pointer; }}
  button.primary {{ background: #514057; color: #fff; border-color: #514057; }}
  button:disabled {{ opacity: .5; cursor: default; }}
  .legend {{ display: flex; gap: 16px; margin: 12px 0; }}
  .legend span::before {{ content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 50%;
                          margin-right: 6px; vertical-align: middle; }}
  .legend .c::before {{ background: #2563eb; }}
  .legend .s::before {{ background: #f59e0b; }}
  .legend .t::before {{ background: #059669; }}
  .ratio {{ font-variant-numeric: tabular-nums; }}
</style>
</head>
<body>
<header>
  <h1>甲型/甲长关键点标注</h1>
  <span class="muted">依次点击：<b>甲根</b> → <b>微笑线</b> → <b>前缘</b>；点错了按「重标本张」。</span>
  <span id="progress" class="muted"></span>
  <button id="prev">上一张</button>
  <button id="next">下一张</button>
  <button id="reset">重标本张</button>
  <button id="export" class="primary">导出 JSONL</button>
</header>
<main>
  <div class="legend">
    <span class="c">甲根（甲小皮一侧中点）</span>
    <span class="s">微笑线（甲床与游离缘交界）</span>
    <span class="t">前缘（指尖侧中点）</span>
    <span id="ratio" class="muted ratio"></span>
  </div>
  <div id="stage" class="stage"><img id="photo" alt="待标注素材"/></div>
  <p class="muted">看不清就跳过（不要猜）：甲根或微笑线不可辨时按「跳过」。</p>
  <button id="skip">跳过本张</button>
</main>
<script>
const API = 'http://127.0.0.1:8000';
const ITEMS = {items};
const STORE = 'nail-keypoint-annotations-v1';
const state = JSON.parse(localStorage.getItem(STORE) || '{{}}');
let index = 0;
{index_init}

const ORDER = ['cuticle', 'smile', 'tip'];
const LABEL = {{cuticle: '甲根', smile: '微笑线', tip: '前缘'}};
const photo = document.getElementById('photo');
const stage = document.getElementById('stage');

function current() {{ return ITEMS[index % ITEMS.length]; }}
function draft() {{
  const sha = current();
  state[sha] = state[sha] || {{image_sha: sha, points: [], skipped: false}};
  return state[sha];
}}
function save() {{ localStorage.setItem(STORE, JSON.stringify(state)); }}

function render() {{
  const item = current();
  photo.src = API + '/api/images/' + item;
  photo.onload = draw;
  document.getElementById('progress').textContent =
    (index + 1) + ' / ' + ITEMS.length + ' · 已完成 ' +
    Object.values(state).filter(v => v.points.length === 3 || v.skipped).length + ' 张';
  draw();
}}

function draw() {{
  stage.querySelectorAll('.dot,.line').forEach(node => node.remove());
  const item = draft();
  const scale = photo.clientWidth / photo.naturalWidth;
  const ratio = document.getElementById('ratio');
  item.points.forEach((point, order) => {{
    const dot = document.createElement('div');
    dot.className = 'dot ' + ORDER[order];
    dot.style.left = (point[0] * scale) + 'px';
    dot.style.top = (point[1] * scale) + 'px';
    stage.appendChild(dot);
  }});
  if (item.points.length === 3) {{
    const [a, b, c] = item.points;
    const bed = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const free = Math.hypot(c[0] - b[0], c[1] - b[1]);
    const value = bed > 0 ? free / bed : 0;
    const band = value <= 0.2 ? '短甲' : (value <= 0.5 ? '中长甲' : '长甲');
    ratio.textContent = 'ratio=' + value.toFixed(3) + ' → ' + band;
  }} else {{
    ratio.textContent = item.points.length === 0 ? '' : '下一个点：' + LABEL[ORDER[item.points.length]];
  }}
}}

stage.addEventListener('click', (event) => {{
  if (photo.naturalWidth === 0) return;
  const box = photo.getBoundingClientRect();
  const item = draft();
  if (item.points.length >= 3) return;
  const scale = photo.naturalWidth / photo.clientWidth;
  item.points.push([
    Math.round((event.clientX - box.left) * scale * 100) / 100,
    Math.round((event.clientY - box.top) * scale * 100) / 100
  ]);
  save();
  draw();
  if (item.points.length === 3) save();
}});

document.getElementById('reset').onclick = () => {{
  const sha = current();
  state[sha] = {{image_sha: sha, points: [], skipped: false}};
  save(); draw();
}};
document.getElementById('skip').onclick = () => {{
  const item = draft(); item.points = []; item.skipped = true;
  save(); next();
}};
document.getElementById('prev').onclick = () => {{ index = Math.max(0, index - 1); render(); }};
document.getElementById('next').onclick = next;
document.getElementById('export').onclick = () => {{
  const lines = Object.values(state)
    .filter(item => item.points.length === 3)
    .map(item => JSON.stringify({{
      version: 1, image_sha: item.image_sha,
      image_size: [SIZES[item.image_sha][0], SIZES[item.image_sha][1]],
      cuticle: item.points[0], smile: item.points[1], tip: item.points[2],
      annotator: '', note: ''
    }}));
  const blob = new Blob([lines.join('\\n') + '\\n'], {{type: 'application/jsonl'}});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = 'keypoint-annotations.jsonl';
  link.click();
}};
function next() {{ index = (index + 1) % ITEMS.length; render(); }}
render();
</script>
</body>
</html>
"""


def build(root=DEFAULT_ROOT, *, limit=40, offset=0, only_review=False):
    """从库里取待标注素材（只读）；返回 (sha 列表, {sha: [w, h]})。"""
    root = Path(root)
    with sqlite3.connect(f"file:{root / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        # 内容类型在 image_tags 里（crawler_assets 只存采集元数据）
        condition = ("" if not only_review else
                     " AND json_extract(t.payload,'$.content_type')='finished'")
        rows = db.execute(
            "SELECT a.sha256,a.payload FROM crawler_assets a LEFT JOIN image_tags t "
            "ON t.image_sha=a.sha256 AND t.version='v2' WHERE 1=1" + condition +
            " ORDER BY a.sha256 LIMIT ? OFFSET ?", (int(limit), int(offset))).fetchall()
    items, sizes = [], {}
    for sha, payload in rows:
        data = json.loads(payload)
        width, height = data.get("width"), data.get("height")
        if not width or not height:
            continue
        items.append(sha)
        sizes[sha] = [width, height]
    return items, sizes


def write_page(items, sizes, out=DEFAULT_OUT, *, start=0, template=TEMPLATE):
    """渲染标注页；`items` 为空时仍生成可用页面（提示无素材）。"""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    html = template.format(items=json.dumps(items, ensure_ascii=False),
                           index_init=f"const SIZES = {json.dumps(sizes)};\nindex = {int(start)};")
    out.write_text(html, encoding="utf-8")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--finished-only", action="store_true")
    args = parser.parse_args(argv)
    items, sizes = build(args.root, limit=args.limit, offset=args.offset, only_review=args.finished_only)
    path = write_page(items, sizes, args.out, start=args.start)
    print(json.dumps({"page": str(path), "images": len(items)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())