# -*- coding: utf-8 -*-
"""编码专家（代码编辑模型）：对话式生成精装 HTML 页面，可读后台只读数据。
- 上游：DeepSeek 官方 OpenAI 兼容 API（config.CODER_*），默认模型 deepseek-v4-flash
- 增量功能：不影响问答/速答/知识库；未配置 Key 时端点返回不可用提示
- 数据边界：发送给云端的是 需求文字 + 数据源字段契约（示例样本 1 条）；页面运行时
  由浏览器 fetch 本地 /api 只读接口取数，台账明细不出网
"""
import json
import re
import time
import urllib.error
import urllib.request

from app import config
from app.services import disease_map  # noqa: F401 预留（后续可识别病害字段）

# 页面视觉基线（对齐前端 design tokens：深蓝主色/白卡片/浅灰底/圆角阴影）
DESIGN_BASELINE = """你是资深前端工程师。生成【单个自包含 HTML 文件】的页面，要求：
1. 视觉风格：精装 dashboard 质感——浅灰底(#F4F6FA) + 白色卡片(圆角12~16px、细边框 #E2E8F0、柔和阴影)，
   主色深蓝 #1E40AF、辅助蓝 #2563EB、成功绿 #16A34A、警示橙 #D97706、文字 #0F172A/#64748B。
2. 卡片标题用 14px 600 字重；数据用等宽字体或大数字；合理使用栅格(grid/auto-fit)、间距、hover 过渡；
   可配内联 SVG 图标/简单柱状图(纯 CSS 或 SVG，禁止外链 CDN)。
3. 字体栈：system-ui, -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif。
4. 页面整体居中容器 max-width 1100px，四周 20px 内边距；顶部可加标题与副标题区。
5. 数据获取：只能 fetch 相对路径 /api/... 的只读 GET 接口（同源），不能写库、不能请求外网域名。
6. 输出仅返回完整 HTML（含 <!DOCTYPE html>），不要用 ```html 代码块包裹，不要额外解释。
7. 数据加载必须统一使用这个助手函数（支持离线快照与在线两种模式）：
   async function load(url) {
     if (window.__INLINE__ && url in window.__INLINE__) return window.__INLINE__[url];
     const r = await fetch(url); return r.json();
   }
   即：先用 window.__INLINE__[url]，没有才 fetch(url)。只允许调用契约里给出的固定 URL，
   禁止自行拼接动态 URL；搜索/筛选/过滤一律在页面内存中完成。
8. 页面必须包含 @media print 打印样式：隐藏按钮/提示条等交互元素，输出干净内容。"""

# 允许的规范/通用集合（页面可选数据源白名单）
SPEC_COLLECTIONS = [
    (config.GENERAL_COLLECTION, "通用养护知识"),
    (config.JTG5310_FULL_COLLECTION, "JTG5310 决策规范全文"),
    (config.CJJ36_FULL_COLLECTION, "CJJ36 城镇道路规范全文"),
    (config.CEMENT_SPEC_COLLECTION, "JTJ073.1 水泥路面规范全文"),
    (config.ASPHALT_SPEC_COLLECTION, "JTG5142 沥青路面规范全文"),
]

# 固定数据源 URL 模板（export 快照据此现取数据；必须与页面契约 URL 完全一致）
RISK_STATS_URL = "/api/v1/risk/stats"
RISK_POINTS_URL = "/api/v1/risk/points?limit=500"
PRICE_URL = "/api/v1/knowledge/price-items?keyword="
TENANTS_URL = "/api/v1/auth/tenants"


def is_ready() -> bool:
    return config.CODER_ENABLED and bool(config.CODER_API_KEY)


def _http_json(url: str, payload: dict, timeout: int = 240):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {config.CODER_API_KEY}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _collection_sample(collection: str, limit: int = 1):
    """取集合 1 条样本 payload（供字段契约），集合不存在/为空返回空"""
    try:
        from app.services import retrieval
        client = retrieval.get_client()
        res = client.scroll(collection_name=collection, limit=limit,
                            with_payload=True, with_vectors=False)
        pts = res[0]
        if not pts:
            return {}
        pl = pts[0].payload or {}
        out = {k: v for k, v in pl.items() if k != "text"}
        out["text"] = str(pl.get("text", ""))[:120]
        return out
    except Exception:
        return {}


def _build_contract(sources: list) -> tuple:
    """把前端选择的数据源校验成 {label, url, sample, note} 契约列表。
    只允许 租户集合(code)/规范集合/通用集合/价格清单；校验集合存在。
    返回 (contract_text, errors[])
    """
    from app import db
    from app.services import retrieval
    client = retrieval.get_client()
    existing = {c.name for c in client.get_collections().collections}
    contract, errors = [], []

    for s in sources or []:
        stype = s.get("type")
        try:
            if stype == "tenant":
                code = str(s.get("tenant_id", "")).strip()
                tenant = db.get_tenant(code)
                if not tenant:
                    errors.append(f"租户不存在: {code}")
                    continue
                col = tenant["collection"]
                label = f"租户台账[{tenant['name']}]"
            elif stype == "collection":
                col = str(s.get("collection", "")).strip()
                if col not in {c for c, _ in SPEC_COLLECTIONS}:
                    errors.append(f"不允许的数据集合: {col}")
                    continue
                label = next(n for c, n in SPEC_COLLECTIONS if c == col)
            elif stype == "price_items":
                contract.append({"label": "细目清单标准价",
                                 "url": "/api/v1/knowledge/price-items?keyword=",
                                 "sample": {"no": "B202-3-1", "name": "…", "unit": "m²", "price": 123.5},
                                 "note": "查询参数 keyword=病害/工艺名"})
                continue
            elif stype == "risk_stats":
                contract.append({"label": "巡检风险聚合统计",
                                 "url": "/api/v1/risk/stats",
                                 "sample": {"total": 2828,
                                            "by_level": [{"level": 1, "n": 1587}],
                                            "by_road": [{"name": "S81", "n": 900}],
                                            "by_org": [{"name": "hneg", "n": 2828}],
                                            "by_city": [{"name": "431100", "n": 1500}],
                                            "by_type": [{"name": 9200467155125920, "n": 500}],
                                            "daily": [{"day": "2026-08-21", "n": 300}]},
                                 "note": "适合做统计看板：总量卡、等级分布、路段/机构 Top、近14日趋势"})
                continue
            elif stype == "risk_points":
                contract.append({"label": "巡检风险明细抽样",
                                 "url": RISK_POINTS_URL,
                                 "sample": {"id": 1, "risk_type": 9200467155125920, "risk_level": 1,
                                            "road_name": "S81", "org_code": "hneg",
                                            "crt_time": "2026-08-21 16:04:24",
                                            "longitude": 111.55, "latitude": 25.39,
                                            "formatted_address": "…"},
                                 "note": "返回 {points:[...]}；URL 固定不带参数，等级/路段等筛选在页面内存完成"})
                continue
            elif stype == "tenants":
                contract.append({"label": "全部租户列表",
                                 "url": "/api/v1/auth/tenants",
                                 "sample": {"name": "…", "code": "…", "collection": "…"}})
                continue
            else:
                errors.append(f"未知数据源类型: {stype}")
                continue
            if col not in existing:
                errors.append(f"集合不存在: {col}（先导入数据）")
                continue
            sample = _collection_sample(col)
            contract.append({"label": label, "url": f"/api/v1/knowledge/points?collection={col}&limit=1000",
                             "sample": sample, "note": "points 返回 {points:[{payload}]}；payload.text 为正文"})
        except Exception as e:
            errors.append(f"数据源处理失败: {e}")

    if not contract:
        text = "（未选择数据源：请用静态示例数据/占位卡片展示，并写明'演示数据'）"
    else:
        lines = ["可用数据接口（页面内 fetch 相对路径调用）："]
        for c in contract:
            sample = json.dumps(c.get("sample", {}), ensure_ascii=False)[:400]
            lines.append(f"- [{c['label']}] GET {c['url']}\n  字段示例: {sample}")
            if c.get("note"):
                lines.append(f"  说明: {c['note']}")
        text = "\n".join(lines)
    return text, errors


def build_system_prompt(sources: list) -> str:
    contract, errors = _build_contract(sources)
    return DESIGN_BASELINE + "\n\n【可用数据】\n" + contract + \
        ("\n\n【提示】" + "; ".join(errors) if errors else "")


def _strip_fence(content: str) -> str:
    """去掉模型可能加的 ```html 围栏"""
    t = content.strip()
    m = re.search(r"```(?:html|HTML)?\s*(.*?)```", t, re.S)
    if m:
        return m.group(1).strip()
    return t


# ============================================================
# 导出：离线快照 / Word 包装
# ============================================================

def contract_urls(sources: list) -> tuple:
    """把数据源解析为固定 URL 清单（与页面契约一致）。返回 (urls, notes[])"""
    from app import db
    from app.services import retrieval
    client = retrieval.get_client()
    existing = {c.name for c in client.get_collections().collections}
    urls, notes = [], []
    for s in sources or []:
        stype = s.get("type")
        try:
            if stype == "tenant":
                tenant = db.get_tenant(str(s.get("tenant_id", "")).strip())
                if not tenant:
                    notes.append("租户不存在，已跳过")
                    continue
                urls.append(f"/api/v1/knowledge/points?collection={tenant['collection']}&limit=1000")
            elif stype == "collection":
                col = str(s.get("collection", "")).strip()
                if col not in {c for c, _ in SPEC_COLLECTIONS}:
                    notes.append(f"不允许的数据集合: {col}")
                    continue
                urls.append(f"/api/v1/knowledge/points?collection={col}&limit=1000")
            elif stype == "risk_stats":
                urls.append(RISK_STATS_URL)
            elif stype == "risk_points":
                urls.append(RISK_POINTS_URL)
            elif stype == "tenants":
                urls.append(TENANTS_URL)
            elif stype == "price_items":
                notes.append("细目清单为动态关键词查询，离线快照不包含（在线页面可查）")
        except Exception as e:
            notes.append(f"数据源处理失败: {e}")
    return list(dict.fromkeys(urls)), notes


def _fetch_url_data(url: str) -> dict:
    """服务端现取单个固定 URL 的数据（返回结构与对应 GET 接口一致）"""
    from app import db
    from app.services import risk_stats

    if url == RISK_STATS_URL:
        return risk_stats.stats()
    if url == RISK_POINTS_URL:
        return {"points": risk_stats.points(limit=500)}
    if url == TENANTS_URL:
        return db.list_tenants()
    if url.startswith("/api/v1/knowledge/points?collection="):
        from app.services import retrieval
        import urllib.parse
        qs = urllib.parse.parse_qs(url.split("?", 1)[1])
        col = qs.get("collection", [""])[0]
        limit = int(qs.get("limit", ["1000"])[0])
        client = retrieval.get_client()
        try:
            res = client.scroll(collection_name=col, limit=min(limit, 1000),
                                with_payload=True, with_vectors=False)
        except Exception:
            return {"collection": col, "count": 0, "points": []}
        return {"collection": col, "count": len(res[0]),
                "points": [{"id": str(p.id), "payload": p.payload} for p in res[0]]}
    return {}


def build_snapshot(html: str, sources: list) -> dict:
    """导出离线快照版：按 sources 现取数据注入 window.__INLINE__"""
    urls, notes = contract_urls(sources)
    inline = {}
    fail = []
    for u in urls:
        try:
            inline[u] = _fetch_url_data(u)
        except Exception as e:
            fail.append(f"{u}: {e}")
    script = "<script>window.__INLINE__ = " + json.dumps(inline, ensure_ascii=False) + ";</script>"
    if "</head>" in html:
        out = html.replace("</head>", script + "</head>", 1)
    else:
        out = script + html
    return {"ok": True, "html": out, "urls": urls, "notes": notes + fail,
            "inline_entries": len(inline)}


_WORD_HEAD = ('<html xmlns:o="urn:schemas-microsoft-com:office:office" '
              'xmlns:w="urn:schemas-microsoft-com:office:word" '
              'xmlns="http://www.w3.org/TR/REC-html40">'
              '<head><meta charset="utf-8"><title>编码专家报告</title>'
              '<!--[if gte mso 9]><xml><w:WordDocument><w:View>Print</w:View>'
              '<w:Zoom>100</w:Zoom></w:WordDocument></xml><![endif]-->'
              '<style>@page{size:A4;margin:1.8cm;} body{font-family:"Microsoft YaHei",sans-serif;font-size:10.5pt;} '
              'table{border-collapse:collapse;} td,th{border:1px solid #999;padding:4px 8px;font-size:10pt;}</style>'
              '</head><body>')


def build_word(html: str, sources: list) -> dict:
    """Word(.doc) 包装：建议传入"静态报告版 HTML"（数据内联在 DOM，不依赖 JS 渲染）。
    若传入的是 JS 渲染页，Word 打开时脚本不执行，动态内容会为空（使用前提示用户）。
    """
    body = html
    mb = re.search(r"<body[^>]*>(.*)</body>", html, re.S | re.I)
    if mb:
        body = mb.group(1)
    return {"ok": True, "content": _WORD_HEAD + body + "</body></html>", "notes": []}


def chat_stream(messages: list, sources: list, current_html: str = "") -> dict:
    """流式生成 HTML：DeepSeek SSE 逐段输出。生成器 yield：
    {"event":"meta","data":{model, note?}} → {"event":"token","data":str}… → {"event":"done","data":{html, latency_s, model}}
    异常时 yield {"event":"error","data":{error}}
    """
    if not is_ready():
        yield {"event": "error", "data": {"error": "编码专家未启用：请配置 CODER_ENABLED=1 与 CODER_API_KEY"}}
        return
    sys_prompt = build_system_prompt(sources)
    msgs = [{"role": "system", "content": sys_prompt}]
    for m in messages:
        role = "assistant" if m.get("role") == "assistant" else "user"
        msgs.append({"role": role, "content": str(m.get("content", ""))})
    if current_html:
        msgs.append({"role": "user",
                     "content": f"这是当前页面版本（用户要求在其基础上修改）:\n\n{current_html[:30000]}"})
    payload = {
        "model": config.CODER_MODEL,
        "messages": msgs,
        "temperature": 0.2,
        "max_tokens": config.CODER_MAX_TOKENS,
        "stream": True,
        "thinking": {"type": "disabled"},
    }
    yield {"event": "meta", "data": {"model": config.CODER_MODEL}}
    req = urllib.request.Request(
        config.CODER_API_BASE.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {config.CODER_API_KEY}"},
    )
    t0 = time.time()
    chunks = []
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "ignore").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except Exception:
                    continue
                delta = ((obj.get("choices") or [{}])[0].get("delta") or {}).get("content", "")
                if delta:
                    chunks.append(delta)
                    yield {"event": "token", "data": delta}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")[:300]
        yield {"event": "error", "data": {"error": f"上游 HTTP {e.code}: {body}"}}
        return
    except Exception as e:
        yield {"event": "error", "data": {"error": f"调用失败: {e}"}}
        return
    full = _strip_fence("".join(chunks))
    yield {"event": "done", "data": {"html": full,
                                     "latency_s": round(time.time() - t0, 1),
                                     "model": config.CODER_MODEL}}


def chat(messages: list, sources: list, current_html: str = "") -> dict:
    """调 DeepSeek 生成 HTML。
    messages: [{role, content}] 对话历史（用户最新需求在最后）
    current_html: 上一版页面（多轮迭代修改时传入）
    """
    if not is_ready():
        return {"ok": False, "error": "编码专家未启用：请配置 CODER_ENABLED=1 与 CODER_API_KEY"}
    sys_prompt = build_system_prompt(sources)
    msgs = [{"role": "system", "content": sys_prompt}]
    for m in messages:
        role = "assistant" if m.get("role") == "assistant" else "user"
        msgs.append({"role": role, "content": str(m.get("content", ""))})
    if current_html:
        msgs.append({"role": "user", "content":
                     f"这是当前页面版本（用户要求在其基础上修改）:\n\n{current_html[:30000]}"})
    payload = {
        "model": config.CODER_MODEL,
        "messages": msgs,
        "temperature": 0.2,
        "max_tokens": config.CODER_MAX_TOKENS,
        "stream": False,
        # deepseek-v4-flash 为思考型模型：关闭思考，避免推理占满 token 预算导致正文为空
        "thinking": {"type": "disabled"},
    }
    t0 = time.time()
    try:
        data = _http_json(config.CODER_API_BASE.rstrip("/") + "/chat/completions", payload)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")[:300]
        return {"ok": False, "error": f"上游 HTTP {e.code}: {body}"}
    except Exception as e:
        return {"ok": False, "error": f"调用失败: {e}"}
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError):
        return {"ok": False, "error": f"响应结构异常: {str(data)[:200]}"}
    return {"ok": True, "html": _strip_fence(content),
            "model": data.get("model", config.CODER_MODEL),
            "latency_s": round(time.time() - t0, 1),
            "finish": data.get("choices", [{}])[0].get("finish_reason", "")}
