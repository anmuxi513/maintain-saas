# -*- coding: utf-8 -*-
"""验证 SSE 流式输出：打印事件序列与前若干 token"""
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

body = json.dumps({"query": "沥青路面龟裂，面积100平米，怎么养护？", "tenant_id": 1}).encode("utf-8")
req = urllib.request.Request(
    "http://127.0.0.1:8000/api/v1/ask/stream",
    data=body,
    headers={"Content-Type": "application/json"},
)

event_count = {"search": 0, "token": 0, "done": 0}
token_chars = 0
t0 = __import__("time").time()

with urllib.request.urlopen(req, timeout=900) as resp:
    print("HTTP", resp.status, "| Content-Type:", resp.headers.get("Content-Type"))
    print("=" * 60)
    buffer = ""
    while True:
        chunk = resp.read(1024).decode("utf-8", errors="replace")
        if not chunk:
            break
        buffer += chunk
        while "\n\n" in buffer:
            raw_event, buffer = buffer.split("\n\n", 1)
            ev_type = None
            ev_data = None
            for line in raw_event.splitlines():
                if line.startswith("event:"):
                    ev_type = line[6:].strip()
                elif line.startswith("data:"):
                    ev_data = line[5:].strip()
            if ev_type is None:
                continue
            if ev_type == "search":
                d = json.loads(ev_data)
                event_count["search"] += 1
                print(f"[search] 通用库 {len(d['general_hits'])} 条 | 租户库 {len(d['tenant_hits'])} 条 | 耗时 {d['search_latency_s']}s")
            elif ev_type == "token":
                event_count["token"] += 1
                token_chars += len(ev_data)
                if event_count["token"] <= 3:
                    print(f"[token#{event_count['token']}] {ev_data[:60]!r}")
            elif ev_type == "done":
                d = json.loads(ev_data)
                event_count["done"] += 1
                print(f"[done] 完整回答 {len(d['answer'])} 字 | tokens {d['eval_tokens']} | LLM耗时 {d['llm_latency_s']}s")
                print("-" * 60)
                print("回答前 300 字:", d["answer"][:300])

total = __import__("time").time() - t0
print("=" * 60)
print(f"事件统计: {event_count} | 总耗时 {total:.1f}s | token 字符数 {token_chars}")
print("SSE 流式输出验证", "通过 ✅" if event_count["search"] == 1 and event_count["token"] > 0 and event_count["done"] == 1 else "失败 ❌")
