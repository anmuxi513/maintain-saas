# -*- coding: utf-8 -*-
"""提问编排：双库检索 → 组装提示词 → Ollama 生成 → 结构化输出"""
import json
import time
import urllib.request

from app import config
from . import embed
from . import retrieval


def load_system_prompt():
    with open(config.PROMPT_FILE, "r", encoding="utf-8") as f:
        return f.read()


def build_prompt(query: str, context_general: list, context_tenant: list, context_full: list | None = None) -> str:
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
    # 规范全文段：仅当兜底触发时有内容（保留占位符则替换为空）
    full_text = fmt(context_full) if context_full else "（未触发规范全文检索）"
    return prompt.replace("{{context_full}}", full_text)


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

    # ② 组装提示词并生成
    prompt = build_prompt(query, general, tenant_hits, full_hits)
    llm_result = call_llm(prompt)

    return {
        "tenant_id": tenant_id,
        "query": query,
        "search_latency_s": search_latency,
        "general_hits": general,
        "tenant_hits": tenant_hits,
        "full_hits": full_hits,  # JTG5310 全文兜底命中（可能为空）
        "answer": llm_result["content"],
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
    yield {
        "event": "search",
        "data": {
            "general_hits": general,
            "tenant_hits": tenant_hits,
            "full_hits": full_hits,
            "search_latency_s": search_latency,
            "model": config.LLM_MODEL,
        },
    }

    # ② 流式调用 Ollama
    prompt = build_prompt(query, general, tenant_hits, full_hits)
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
