# -*- coding: utf-8 -*-
"""对比 qwen3.5:4b 与 qwen3:1.7b 的『关闭思考』真实生成速度（本机 Ollama）"""
import time
import json
import urllib.request

OLLAMA = "http://127.0.0.1:11434"
PROMPT = "请用中文简述沥青路面龟裂的养护处置方案，控制在120字以内。"

def gen(model):
    payload = json.dumps({
        "model": model, "prompt": PROMPT, "stream": False,
        "think": False,           # 关闭思考模式（真实问答场景）
        "options": {"num_predict": 180},
    }).encode()
    req = urllib.request.Request(OLLAMA + "/api/generate", data=payload, headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.loads(r.read().decode())
    dt = time.time() - t0
    n = d.get("eval_count", 0)
    return dt, n, d.get("response", "")

for model in ["qwen3:1.7b", "qwen3.5:4b"]:
    try:
        dt, n, resp = gen(model)
        print(f"=== {model} ===")
        print(f"  耗时 {dt:.1f}s | tokens {n} | {n/dt:.1f} tok/s")
        print(f"  输出: {resp[:100]}")
    except Exception as e:
        print(f"=== {model} === FAIL: {type(e).__name__}: {str(e)[:150]}")
