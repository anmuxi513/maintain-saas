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
    # 规范全文段：仅当兜底触发时有内容（带来源标签：JTG5310 / CJJ36）
    def fmt_full(items):
        if not items:
            return "（未触发规范全文检索）"
        out = []
        for it in items:
            src = (it.get("payload") or {}).get("source", "")
            if "JTJ" in str(src):
                tag = "水泥路面规范"
            elif "JTG5142" in str(src) or "沥青路面养护规范" in str(src):
                tag = "沥青路面规范"
            elif "CJJ36" in str(src):
                tag = "CJJ36城镇道路"
            elif "JTG" in str(src):
                tag = "JTG5310"
            else:
                tag = "规范"
            out.append(f"- [{tag}·{it['score']:.3f}] {it['text']}")
        return "\n".join(out)

    full_text = fmt_full(context_full) if context_full else "（未触发规范全文检索）"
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


def _extract_tenant_price(tenant_hits: list, disease_hint: str = "", level_hint: str = "") -> dict:
    """从租户案例命中中提取与病害/等级匹配的面积单价
    返回: {"matched": bool, "unit_price", "disease", "level", "text", "method"}
    选档规则（保证确定性）：
      - 有等级提示 → 取该等级单价
      - 无等级提示 → 优先取「中」档（行业默认）→ 无中档取首个命中
    租户历史案例是最真实的造价依据。
    """
    if not tenant_hits:
        return {"matched": False}

    # 收集同病害各等级的面积单价（同等级多条取第一条）
    by_level: dict = {}
    first_any = None
    for h in tenant_hits[:8]:
        t = h.get("text", "")
        for m in re.finditer(r"单价[：: ]*([\d.]+)\s*元\s*/?\s*(m²|m2|平米|平方米)", t):
            price = float(m.group(1))
            case_disease = ""
            for d in ("龟裂", "坑槽", "坑洞", "沉陷", "车辙", "松散", "麻面", "裂缝", "路面板", "换板"):
                if d in t:
                    case_disease = d
                    break
            if disease_hint and case_disease != disease_hint:
                continue  # 只看同病害案例
            lm = re.search(r"[（(](轻|中|重)[）)]", t)
            case_level = lm.group(1) if lm else ""
            rec = {
                "unit_price": price, "disease": case_disease or disease_hint,
                "level": case_level, "text": t,
            }
            if first_any is None:
                first_any = {**rec, "level": case_level or "中"}
            if case_level and case_level not in by_level:
                by_level[case_level] = {**rec, "level": case_level}

    # 选档
    pick = None
    if level_hint:
        pick = by_level.get(level_hint)
    else:
        pick = by_level.get("中") or first_any
    if not pick:
        return {"matched": False}
    # 补充 method
    pick["matched"] = True
    am = re.search(r"面积[：: ]*([\d.]+)\s*(m²|m2|平米|平方米)", pick["text"])
    pick["area"] = float(am.group(1)) if am else None
    pick["method"] = (
        f"本租户历史案例（{pick['disease'] or '同病害'}"
        f"{('·' + pick['level']) if pick['level'] else ''} "
        f"{pick['unit_price']}元/m²）"
    )
    return pick


def _detect_disease_level(query: str) -> tuple:
    """从提问提取 病害关键词 与 等级（轻/中/重）"""
    disease = ""
    for d in ("龟裂", "坑槽", "坑洞", "沉陷", "车辙", "松散", "麻面", "裂缝", "路面板", "换板"):
        if d in query:
            disease = d
            break
    lm = re.search(r"[（(]?(轻|中|重)[度级]?[）)]?", query)
    level = lm.group(1) if lm else ""
    return disease, level


def _resolve_price_amount(query: str, tenant_hits: list | None = None) -> dict:
    """程序化金额计算（唯一权威，不交 LLM）：
    1) 租户历史面积单价（同病害+等级，元/m²）× 面积 —— 最真实
    2) 无租户历史 → 细目清单标准价
    3) 均无法确定性计价 → 返回空（提示待现场踏勘，绝不编价）
    返回: {"amount_text", "price_info", "matched"}
    """
    from . import price

    disease, level = _detect_disease_level(query)
    # 1. 租户历史面积单价
    if tenant_hits:
        tp = _extract_tenant_price(tenant_hits, disease_hint=disease, level_hint=level)
        if tp.get("matched"):
            # 从 query 取面积（与细目 estimate 同一解析）
            qty = price.price_service._extract_qty_unit(query)[0]
            if qty:
                total = round(tp["unit_price"] * qty, 2)
                txt = f"约 {total} 元（单价{tp['unit_price']}元/m² × {qty}㎡）"
                return {"amount_text": txt, "price_info": tp, "matched": True}

    # 2. 细目清单标准价兜底
    r = price.price_service.estimate(query)
    if r.get("matched"):
        txt = (
            f"约 {r['total']} 元（单价{r['unit_price']}元/{_fmt_unit(r['unit'])}"
            f" × {r['quantity']}{_fmt_unit(r['unit'])}）"
        )
        return {"amount_text": txt, "price_info": r, "matched": True}
    return {"amount_text": "", "price_info": r, "matched": False}


def _fmt_unit(u: str) -> str:
    """单位显示：提取括号内标准单位（立方米(m³)→m³、m²/m 保留）"""
    if not u:
        return u
    u = u.strip()
    m = re.search(r"[（(]([^）)]+)[）)]", u)
    if m:
        inner = m.group(1).strip()
        if inner:
            return inner
    return u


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

    # ② 程序化造价（唯一权威：租户历史面积单价优先 → 细目标准价兜底）
    price_context = _resolve_price_context(query)
    price_amount = _resolve_price_amount(query, tenant_hits)

    # ③ 组装提示词并生成
    prompt = build_prompt(query, general, tenant_hits, full_hits, price_context)
    llm_result = call_llm(prompt)

    # ④ 统一三段式组装（造价由程序决定，LLM 只出方案）
    answer = _assemble_answer(llm_result["content"], price_amount["amount_text"])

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


DISCLAIMER = "> 造价来自历史市场行情价格参考，不做为工程量结算依据。本方案仅供技术参考，最终处置方案需经现场检测和专业人员确认。"


def _assemble_answer(plan_text: str, amount_text: str) -> str:
    """统一组装三段式回答（顺序固定，保证每次一致）：
    建议方案：{方案}
    预估维修金额：{程序金额 | 待现场踏勘后确定}
    {免责声明}
    步骤：清洗 LLM 输出中可能残留的金额行/免责声明/引用符号 → 保留方案 → 追加金额 → 追加免责声明
    """
    # 1. 提取方案正文：去掉 LLM 可能违规输出的金额行/内嵌金额、免责声明、"建议方案："前缀
    plan = plan_text or ""
    # 去掉 LLM 可能输出的"预估维修金额：..."整行
    plan = re.sub(r"^.*预估维修金额[:：][^\n]*$", "", plan, flags=re.MULTILINE)
    # 去掉免责声明行（无论带不带 >）
    plan = re.sub(r"^>?\s*造价来自[^\n]*$", "", plan, flags=re.MULTILINE)
    # 去掉方案正文里内嵌的价格信息（单价X元/总价X元/约X元/预计费用X元/参考价X元 等，与金额行重复且不稳定）
    plan = re.sub(r"[，,。;；\s]*(?:单|总|参考)价[^，,。;；\n]*?[\d.]+\s*元[^，,。;；\n]*", "", plan)
    plan = re.sub(r"[，,。;；\s]*(?:预计|预估)?费用[^，,。;；\n]*?[\d.]+\s*元[^，,。;；\n]*", "", plan)
    plan = re.sub(r"[，,。;；\s]*(?:约|造价约|费用约)\s*[\d.]+\s*元[^，,。;；\n]*", "", plan)
    plan = re.sub(r"[，,。;；\s]*[\d.]+\s*元[^，,。;；\n]*", "", plan)
    # 去掉"建议方案："前缀（统一由下面组装）
    plan = re.sub(r"^建议方案[:：]\s*", "", plan)
    # 去掉引用符号残留、清理多余空行与首尾逗号
    plan = plan.replace(">", "").strip()
    plan = plan.strip("，,。;；")
    plan = re.sub(r"\n{2,}", "\n", plan).strip()

    amount_line = f"预估维修金额：{amount_text}" if amount_text else "预估维修金额：待现场踏勘后确定"

    # 2. 组装（空行分隔 → 前端 marked 渲染为独立段落：方案 / 金额 / 免责声明）
    parts = [f"建议方案：{plan}", amount_line, DISCLAIMER]
    return "\n\n".join(parts)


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

    # ④ 统一三段式组装（与 ask() 同一规则）
    price_amount = _resolve_price_amount(query, tenant_hits)
    full_answer = _assemble_answer(full_answer, price_amount["amount_text"])

    yield {
        "event": "done",
        "data": {
            "answer": full_answer,
            "price_amount": price_amount["amount_text"],
            "price_standard": price_context,
            "eval_tokens": (final_obj or {}).get("eval_count", 0),
            "llm_latency_s": llm_latency,
            "model": config.LLM_MODEL,
        },
    }
