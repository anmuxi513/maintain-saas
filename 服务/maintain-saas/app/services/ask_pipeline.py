# -*- coding: utf-8 -*-
"""提问编排：双库检索 → 组装提示词 → Ollama 生成 → 结构化输出"""
import json
import re
import time
import urllib.request

from app import config
from . import embed
from . import retrieval


def load_system_prompt():
    with open(config.PROMPT_FILE, "r", encoding="utf-8") as f:
        return f.read()


def build_prompt(query: str, context_general: list, context_tenant: list, context_full: list | None = None,
                 context_price: str = "") -> str:
    template = load_system_prompt()

    def fmt(items):
        if not items:
            return "（无匹配内容）"
        return "\n".join(f"- [{it['score']:.3f}] {it['text']}" for it in items)

    prompt = (
        template
        .replace("{{context_general}}", fmt(context_general))
        .replace("{{context_tenant}}", fmt(context_tenant))
        .replace("{{query}}", query)
    )
    # 规范全文段：仅当兜底触发时有内容
    full_text = fmt(context_full) if context_full else "（未触发规范全文检索）"
    prompt = prompt.replace("{{context_full}}", full_text)
    # 细目清单标准价段
    price_text = context_price if context_price else "（未匹配到细目清单标准单价）"
    return prompt.replace("{{context_price}}", price_text)


def _resolve_price_context(query: str) -> str:
    """用细目清单匹配 query，返回价格上下文文本（供提示词引用）"""
    from . import price
    r = price.price_service.estimate(query)
    if r.get("matched"):
        return (f"细目清单标准价：{r['detail']}，合计约 {r['total']} 元"
                f"（来源：{r['chapter']}，合同台账细目清单）")
    if r.get("candidate"):
        return f"细目清单提示：{r['reason']}"
    return ""


def _resolve_price_amount(query: str) -> dict:
    """程序化金额计算：返回 {amount_text, price_info}，供后端强制写入金额字段"""
    from . import price
    r = price.price_service.estimate(query)
    if r.get("matched"):
        return {
            "amount_text": f"约 {r['total']} 元（{r['item_no']} {r['item_name']}，单价{r['unit_price']}元/{r['unit']} × {r['quantity']}{r['unit']}，细目清单标准价）",
            "price_info": r,
        }
    return {"amount_text": "", "price_info": r}


def _extract_tenant_price(tenant_hits: list) -> str:
    """从租户案例命中中提取单价/总价信息（供金额引用）"""
    for h in tenant_hits[:3]:
        t = h.get("text", "")
        # 找"单价XX元/m²"或"总价XX元"
        for m in re.finditer(r"单价[：: ]*([\d.]+)\s*元", t):
            price = float(m.group(1))
            # 找匹配的面积
            am = re.search(r"面积[：: ]*([\d.]+)\s*(m²|m2|平米|平方米)", t)
            area = float(am.group(1)) if am else None
            return {"unit_price": price, "area": area, "text": t}
    return ""


def call_llm(prompt: str) -> dict:
    payload = {
        "model": config.LLM_MODEL,
        "messages": [{"role": "system", "content": prompt}],
        "think": False,  # qwen3.5 混合推理模型：关闭思考模式，提升响应速度
        "stream": False,
        "options": {
            "temperature": config.TEMPERATURE,
            "top_p": config.TOP_P,
            "num_ctx": config.NUM_CTX,
        },
    }
    req = urllib.request.Request(
        config.OLLAMA_HOST + "/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed = time.time() - t0
    return {
        "content": data["message"]["content"],
        "eval_count": data.get("eval_count", 0),
        "latency_s": round(elapsed, 2),
    }


def ask(query: str, tenant_id: int | str) -> dict:
    """核心编排入口"""
    # 集合名由服务端映射（tenant_id/code → collection），客户端不可指定
    from app import db
    tenant = db.get_tenant(tenant_id)
    tenant_collection = tenant["collection"] if tenant else f"collection_tenant_{tenant_id}"
    client = retrieval.get_client()
    retrieval.ensure_collection(client, tenant_collection)

    # ① 并行检索（精选+租户+规范全文兜底）
    t0 = time.time()
    general, tenant_hits, full_hits = retrieval.triple_search(client, tenant_collection, query)
    search_latency = round(time.time() - t0, 2)

    # ② 细目清单标准价（租户无历史价时的兜底单价）
    price_context = _resolve_price_context(query)
    price_amount = _resolve_price_amount(query)

    # ③ 组装提示词并生成
    prompt = build_prompt(query, general, tenant_hits, full_hits, price_context)
    llm_result = call_llm(prompt)

    # ④ 金额增强：若 LLM 未给出金额（写"待踏勘/暂无"）且程序已算出细目价，则强制写入
    answer = llm_result["content"]
    if price_amount["amount_text"]:
        # 检查回答里是否已有租户案例金额（含"元"且有具体数字）
        has_amount = re.search(r"预估维修金额[:：]\s*[^待\n]*[\d.]+ *元", answer)
        if not has_amount:
            # 把"预估维修金额：待..."或"暂无"替换为程序金额；没有该行则追加
            if re.search(r"预估维修金额[:：]", answer):
                answer = re.sub(
                    r"预估维修金额[:：][^\n]*",
                    f"预估维修金额：{price_amount['amount_text']}",
                    answer, count=1,
                )
            else:
                answer = answer.rstrip() + f"\n预估维修金额：{price_amount['amount_text']}"

    return {
        "tenant_id": tenant_id,
        "query": query,
        "search_latency_s": search_latency,
        "general_hits": general,
        "tenant_hits": tenant_hits,
        "full_hits": full_hits,  # JTG5310 全文兜底命中（可能为空）
        "price_standard": price_context,  # 细目清单标准价（可能为空）
        "price_amount": price_amount["amount_text"],  # 程序化金额（可能为空）
        "answer": answer,
        "llm_latency_s": llm_result["latency_s"],
        "eval_tokens": llm_result["eval_count"],
        "model": config.LLM_MODEL,
    }


def resolve_tenant_collection(tenant_id: int | str) -> str:
    """服务端解析租户集合名（复用 ask 的逻辑）"""
    from app import db
    tenant = db.get_tenant(tenant_id)
    return tenant["collection"] if tenant else f"collection_tenant_{tenant_id}"


def ask_stream(query: str, tenant_id: int | str):
    """SSE 流式编排：yield 事件 dict（search / token / done）"""
    tenant_collection = resolve_tenant_collection(tenant_id)
    client = retrieval.get_client()
    retrieval.ensure_collection(client, tenant_collection)

    # ① 检索（同步完成，先发给前端）
    t0 = time.time()
    general, tenant_hits, full_hits = retrieval.triple_search(client, tenant_collection, query)
    search_latency = round(time.time() - t0, 2)

    # ② 细目清单标准价上下文
    price_context = _resolve_price_context(query)
    yield {
        "event": "search",
        "data": {
            "general_hits": general,
            "tenant_hits": tenant_hits,
            "full_hits": full_hits,
            "price_standard": price_context,
            "search_latency_s": search_latency,
            "model": config.LLM_MODEL,
        },
    }

    # ③ 流式调用 Ollama
    prompt = build_prompt(query, general, tenant_hits, full_hits, price_context)
    payload = {
        "model": config.LLM_MODEL,
        "messages": [{"role": "system", "content": prompt}],
        "think": False,
        "stream": True,
        "keep_alive": "30m",  # 模型常驻，避免频繁重载
        "options": {
            "temperature": config.TEMPERATURE,
            "top_p": config.TOP_P,
            "num_ctx": config.NUM_CTX,
        },
    }
    req = urllib.request.Request(
        config.OLLAMA_HOST + "/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    gen_start = time.time()
    chunks = []
    final_obj = None
    with urllib.request.urlopen(req, timeout=900) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="ignore").strip()
            if not line:
                continue
            obj = json.loads(line)
            final_obj = obj
            delta = obj.get("message", {}).get("content", "")
            if delta:
                chunks.append(delta)
                yield {"event": "token", "data": delta}

    llm_latency = round(time.time() - gen_start, 2)
    full_answer = "".join(chunks)
    yield {
        "event": "done",
        "data": {
            "answer": full_answer,
            "eval_tokens": (final_obj or {}).get("eval_count", 0),
            "llm_latency_s": llm_latency,
            "model": config.LLM_MODEL,
        },
    }
