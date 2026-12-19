"""N03 多图能力可行性探针（真实推理，独立于 pytest）。

目的：确认 qwen2.5vl:7b 能否在一次请求中接收多张图并按 IMAGE_n 顺序引用。
不是识别准确率测试，不产生任何业务标签。
"""
import base64
import io
import json

import httpx
from PIL import Image, ImageDraw, ImageFont

PROMPT = "有两张图片，按发送顺序分别是 IMAGE_0 和 IMAGE_1。只回答两个大写字母，用逗号分隔，例如 X,Y。"


def render(letter):
    image = Image.new("RGB", (384, 384), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.load_default(size=260)
    except TypeError:
        font = ImageFont.load_default()
    draw.text((90, 40), letter, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def ask(letters, model="qwen2.5vl:7b"):
    body = {"model": model, "stream": False, "options": {"temperature": 0, "num_predict": 16},
            "messages": [{"role": "user", "content": PROMPT, "images": [render(x) for x in letters]}]}
    with httpx.Client(timeout=180, trust_env=False) as client:
        response = client.post("http://127.0.0.1:11434/api/chat", json=body)
        response.raise_for_status()
        return response.json()["message"]["content"].strip()


def main():
    trials = []
    for letters in (("A", "B"), ("B", "A"), ("C", "D")):
        answer = ask(letters)
        expected = ",".join(letters)
        normalized = answer.replace(" ", "").replace("，", ",").upper()
        trials.append({"images": list(letters), "expected": expected, "answer": answer,
                       "order_ok": normalized == expected})
    print(json.dumps({"model": "qwen2.5vl:7b", "trials": trials,
                      "passed": sum(t["order_ok"] for t in trials), "total": len(trials)},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
