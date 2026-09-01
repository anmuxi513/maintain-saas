# -*- coding: utf-8 -*-
"""通过 vite 代理(5174)验证 SSE 流式提问"""
import json
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

body = json.dumps({"query": "沥青路面龟裂，缝宽3mm，面积120平米，怎么养护大概多少钱？", "tenant_id": "muni3"}).encode("utf-8")
req = urllib.request.Request(
    "http://127.0.0.1:5174/api/v1/ask/stream",
    data=body,
    headers={"Content-Type": "application/json"},
)

count = {"search": 0, "token": 0, "done": 0}
t0 = time.time()

with urllib.request.urlopen(req, timeout=900) as resp:
    print("HTTP", resp.status, "|", resp.headers.get("Content-Type"))
    print("=" * 56)
    buf = ""
    while True:
        chunk = resp.read(2048).decode("utf-8", errors="replace")
        if not chunk:
            break
        buf += chunk
        while "\n\n" in buf:
            raw, buf = buf.split("\n\n", 1)
            ev_type = ev_data = None
            for line in raw.splitlines():
                if line.startswith("event:"):
                    ev_type = line[6:].strip()
                elif line.startswith("data:"):
                    ev_data = line[5:].strip()
            if ev_type == "search":
                d = json.loads(ev_data)
                count["search"] += 1
                print(f"[search] 通用 {len(d['general_hits'])} 条 | 租户 {len(d['tenant_hits'])} 条 | {d['search_latency_s']}s")
            elif ev_type == "token":
                count["token"] += 1
                if count["token"] <= 2:
                    print(f"[token#{count['token']}] {json.loads(ev_data)[:40]!r}")
            elif ev_type == "done":
                d = json.loads(ev_data)
                count["done"] += 1
                print(f"[done] 回答 {len(d['answer'])} 字 | tokens {d['eval_tokens']} | {d['llm_latency_s']}s")
                print("-" * 56)
                print(d["answer"][:220])

total = time.time() - t0
ok = count["search"] == 1 and count["token"] > 0 and count["done"] == 1
print("=" * 56)
print(f"事件 {count} | 总耗时 {total:.1f}s | 前端代理 SSE 验证 {'通过 ✅' if ok else '失败 ❌'}")
