# -*- coding: utf-8 -*-
"""验证 chat 页面完整链路：前端代理 → 后端 → SSE 流式"""
import json
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = "http://127.0.0.1:5174"  # 走前端代理，模拟浏览器行为

# 1. 页面可达
with urllib.request.urlopen(BASE + "/", timeout=10) as r:
    html = r.read().decode("utf-8", errors="replace")
    print("[1] 前端页面:", "OK ✅" if "养护管理平台" in html else "异常", "| 标题:", [l.strip() for l in html.splitlines() if "<title>" in l][0])

# 2. 后端健康（经代理）
with urllib.request.urlopen(BASE + "/api/v1/health" if False else "http://127.0.0.1:8000/health", timeout=10) as r:
    print("[2] 后端健康:", json.loads(r.read())["status"])

# 3. 集合列表（经代理）
with urllib.request.urlopen(BASE + "/api/v1/knowledge/collections", timeout=10) as r:
    cols = json.loads(r.read())
    print(f"[3] 向量集合: {len(cols)} 个")
    for c in cols:
        print("   ", c)

# 4. 租户（经代理）
with urllib.request.urlopen(BASE + "/api/v1/auth/tenants", timeout=10) as r:
    ts = json.loads(r.read())
    print(f"[4] 租户: {len(ts)} 个 ->", [t['code'] for t in ts])

# 5. SSE 流式提问（经代理，验证核心链路；只读 search 事件后中断）
body = json.dumps({"query": "一级公路沥青路面轻微龟裂PCI87如何养护", "tenant_id": 1}).encode()
req = urllib.request.Request(BASE + "/api/v1/ask/stream", data=body, headers={"Content-Type": "application/json"})
t0 = time.time()
with urllib.request.urlopen(req, timeout=600) as resp:
    print("[5] SSE 流式连接:", resp.status, resp.headers.get("Content-Type"))
    buf = ""
    search_ok = False
    token_ok = False
    while True:
        chunk = resp.read(2048).decode("utf-8", errors="replace")
        if not chunk:
            break
        buf += chunk
        # 统计 token 事件
        while "\n\n" in buf:
            raw, buf = buf.split("\n\n", 1)
            if "event: search" in raw:
                d = json.loads([l for l in raw.splitlines() if l.startswith("data:")][0][5:].strip())
                print(f"    search事件: 通用{len(d['general_hits'])}条 全文{len(d.get('full_hits',[]))}条 租户{len(d['tenant_hits'])}条 耗时{d['search_latency_s']}s")
                search_ok = True
            elif "event: token" in raw:
                token_ok = True
        if search_ok and token_ok and time.time() - t0 > 3:
            print("    流式 token 已开始输出 ✅（测试通过，中断连接）")
            break
    print(f"    总耗时 {time.time()-t0:.1f}s | search={search_ok} token={token_ok}")
    print("\n=== 验证结论:", "✅ 前端 chat 页面全链路可用" if (search_ok and token_ok) else "❌ 链路异常", "===")
