# -*- coding: utf-8 -*-
"""提问编排：双库检索 → 组装提示词 → Ollama 生成 → 结构化输出"""
import json
import logging
import os
import re
import time
import urllib.request

from app import config
from . import disease_map
from . import embed
from . import evidence
from . import fast_quality
from . import price_store
from . import retrieval

log = logging.getLogger("app.ask")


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


def _resolve_price_context(query: str, tenant_code: str | None = None) -> str:
    """用细目清单匹配 query，返回价格上下文文本（供提示词引用）
    tenant_code 非空时：优先该租户的合同细目清单，未命中回退公共清单（文案标注来源）"""
    r = price_store.estimate(query, tenant_code=tenant_code)
    if r.get("matched"):
        src = "本租户合同清单" if r.get("source") == "tenant" else "合同台账细目清单"
        tail = "（本租户清单未含该细目，取公共清单标准价）" if r.get("fallback") else ""
        return (f"细目清单标准价：{r['detail']}，合计约 {r['total']} 元"
                f"（来源：{r['chapter']}，{src}）{tail}")
    if r.get("candidate"):
        return f"细目清单提示：{r['reason']}"
    return ""


_UNIT_PRICE_RE = r"单价[：: ]*([\d.]+)\s*元\s*/?\s*(m²|m2|平米|平方米)"


def _price_from_hit(h) -> float | None:
    """案例包单价：优先 payload.unit_price，旧数据回退 text 正则"""
    pl = h.get("payload") or {}
    raw = str(pl.get("unit_price", "") or "")
    m = re.search(r"\d+(\.\d+)?", raw)
    if m:
        return float(m.group(0))
    tm = re.search(_UNIT_PRICE_RE, h.get("text", ""))
    return float(tm.group(1)) if tm else None


def _level_from_hit(h) -> str:
    pl = h.get("payload") or {}
    raw = str(pl.get("disease_level", "") or "").strip()
    if raw:
        m = re.search(r"轻|中|重", raw)
        if m:
            return m.group(0)
    tm = re.search(r"[（(](轻|中|重)[）)]", h.get("text", ""))
    return tm.group(1) if tm else ""


def _treatment_from_hit(h) -> str:
    """处置方式：优先 payload.treatment，旧数据回退 text 工艺句"""
    pl = h.get("payload") or {}
    t = str(pl.get("treatment", "") or "").strip()
    if t:
        return t
    m = re.search(_DISPOSAL_PATTERNS[0], h.get("text", ""))
    return _strip_tail(m.group(1)) if m else ""


def select_case(query: str, tenant_hits: list) -> dict | None:
    """同案包择优：从租户命中里选出与问题最匹配的【整条案例】。
    一行台账 = 不可拆包（病害+等级+处置方式+单价+面积绑定），方案与金额必须同源。
    选优键：同病（硬过滤）→ 等级贴合 → 路面类型贴合 → 向量分。
    返回 {unit_price, level, treatment, text, payload, road_type, score, disease_name} 或 None。
    """
    qdis = disease_map.resolve_query(query)
    if not qdis or not tenant_hits:
        return None
    qcodes = {d["code"] for d in qdis}
    qnames = {d["name"] for d in qdis}
    qlevel = ""
    lm = re.search(r"[（(]?(轻|中|重)[度级]?[）)]?", query)
    if lm:
        qlevel = lm.group(1)
    q_road = ""
    if "沥青" in query:
        q_road = "沥青"
    elif "水泥" in query or "混凝土" in query:
        q_road = "水泥"

    best = None
    best_key = None
    for h in tenant_hits[:15]:
        pl = h.get("payload") or {}
        text = h.get("text", "")
        # 同病判断（结构化 code 精确 > 文本开头病名 > 开头别名词；防处置方式文字误命中）
        code = str(pl.get("disease_code", "") or "")
        head = text[:40]
        cd = ""
        for dd in ("龟裂", "坑槽", "坑洞", "沉陷", "车辙", "松散", "麻面", "裂缝", "错台", "唧泥", "脱空", "拱起", "啃边"):
            if dd in head:
                cd = dd
                break
        if code in qcodes:
            pass
        elif cd and cd not in qnames:
            continue
        elif not cd and not any(d["word"] in head for d in qdis):
            continue
        level = _level_from_hit(h)
        road = str(pl.get("road_type", "") or "")
        if not road:
            road = "沥青" if ("沥青" in text) else ("水泥" if ("水泥" in text or "混凝土" in text) else "")
        unit_price = _price_from_hit(h)
        treatment = _treatment_from_hit(h)
        # 排序键（数值越大越优先）
        if qlevel:
            lv = 1.0 if level == qlevel else 0.0
        else:
            lv = 1.0 if level == "中" else (0.7 if level else 0.5)
        rv = 1.0 if (q_road and road == q_road) else (0.8 if q_road else 0.5)
        key = (lv, rv, float(h.get("score", 0) or 0))
        if best_key is None or key > best_key:
            best_key = key
            best = {
                "unit_price": unit_price,
                "level": level,
                "treatment": treatment,
                "text": text,
                "payload": pl,
                "road_type": road,
                "score": float(h.get("score", 0) or 0),
                "disease_name": next((n for n in qnames), ""),
            }
    return best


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


def _resolve_price_amount(query: str, tenant_hits: list | None = None,
                          tenant_code: str | None = None) -> dict:
    """程序化金额计算（唯一权威，不交 LLM）：
    1) select_case 同案包（同病+等级+路面最优案例）的面积单价 × 面积 —— 与方案同源
    2) 租户合同细目清单（未命中回退公共清单）标准价兜底 —— 细目取自**唯一档位表**
       （`disease_treatment`，与大屏 `plan_catalog` 同一张档位），工程量优先用户口述数量，
       口述缺失且用户在问价时才用档位的最小工程量（`qty_source=model_min`，回答会注明）
    3) 均无法确定性计价 → 返回空（提示待现场踏勘，绝不编价）
    返回: {"amount_text", "price_info", "matched", "source"}
    source: tenant_case=本租户历史案例 / tenant=本租户合同清单 / public=公共清单 / ""=无
    """
    from . import disease_treatment as dt

    # 1. 租户同案包面积单价（方案与金额来自同一条案例）
    if tenant_hits:
        case = select_case(query, tenant_hits)
        if case and case["unit_price"]:
            # 数量口径统一到唯一映射模块（严格解析 + 口语"30平"兜底，二者都来自同一处正则）
            nm = dt.normalize_text(query)
            qty = nm["qty"] if nm["qty"] is not None else nm["qty_fallback"]
            if qty:
                total = round(case["unit_price"] * qty, 2)
                txt = f"约 {total} 元（单价{case['unit_price']}元/m² × {qty}㎡）"
                case["method"] = (
                    f"本租户历史案例（{case['disease_name'] or '同病害'}"
                    f"{('·' + case['level']) if case['level'] else ''} "
                    f"{case['unit_price']}元/m²）"
                )
                return {"amount_text": txt, "price_info": case, "matched": True,
                        "source": "tenant_case"}

    # 2. 细目清单标准价兜底（租户清单优先，可回退公共清单）
    r = price_store.estimate(query, tenant_code=tenant_code)
    if r.get("matched"):
        txt = (
            f"约 {r['total']} 元（单价{r['unit_price']}元/{_fmt_unit(r['unit'])}"
            f" × {r['quantity']}{_fmt_unit(r['unit'])}）"
        )
        if r.get("qty_source") == "model_min":
            # 用户没口述工程量 → 用档位的最小工程量估的，必须注明，避免被当成实测工程量
            txt += "（用户未口述工程量，按最小计量工程量估算，需现场核实）"
        return {"amount_text": txt, "price_info": r, "matched": True,
                "source": r.get("source", "public")}
    return {"amount_text": "", "price_info": r, "matched": False, "source": ""}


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


def _llm_meta(res: dict, provider: str) -> dict:
    """返回体里的"实际用了哪个模型"元信息（供前端提示已自动切回本地）"""
    used = res.get("provider", provider)
    fb = bool(res.get("fallback"))
    note = ""
    if fb:
        note = f"DeepSeek 不可用，已自动改用本地模型（{res.get('fallback_reason', '')}）"
    return {"provider": used, "fallback": fb, "provider_note": note}


def deepseek_ready() -> bool:
    """DeepSeek 是否已配置（只看 Key；调用失败由 _stream_llm/call_llm 回退兜底）"""
    return bool((config.CODER_API_KEY or "").strip())


FALLBACK_NO_KEY = "未配置 DeepSeek Key（CODER_API_KEY）"
FALLBACK_INTERRUPT = "\n\n> 提示：云端模型连接中断，以上为已生成内容；如需完整回答请重试或改用本地模型。"


def _fallback_reason(exc: BaseException) -> str:
    """把异常压成一行可读原因（用于回退提示，不暴露堆栈）"""
    return f"{type(exc).__name__}: {exc}".replace("\n", " ")[:200]


def _chat_deepseek(prompt: str, max_tokens: int | None = None, json_mode: bool = False) -> dict:
    """DeepSeek 直出（OpenAI 兼容，thinking 关闭，同编码专家已验证链路）
    json_mode=True 时要求返回严格 JSON 对象（用于成因分析等结构化出参）。

    超时：`CODER_TIMEOUT`（默认 120s）。v1/v3 实测 DeepSeek 单次 13~32s，120s 有 4~8 倍余量；
    这样才能在**网络抖动**时快速失败并重试，而不是卡 10 分钟再降级本地模型（本地 241s/段）。
    """
    if not config.CODER_API_KEY:
        raise RuntimeError(FALLBACK_NO_KEY)
    payload = {
        "model": config.CODER_MODEL,
        "messages": [{"role": "system", "content": prompt}],
        "temperature": 0.3,
        "stream": False,
        "thinking": {"type": "disabled"},
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if max_tokens:
        payload["max_tokens"] = max_tokens
    req = urllib.request.Request(
        config.CODER_API_BASE.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {config.CODER_API_KEY}"},
    )
    timeout = int(os.environ.get("CODER_TIMEOUT", "120"))
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed = time.time() - t0
    content = data["choices"][0]["message"]["content"]
    usage = data.get("usage") or {}
    return {"content": content, "eval_count": usage.get("completion_tokens", 0),
            "latency_s": round(elapsed, 2), "model": data.get("model", config.CODER_MODEL),
            "finish_reason": (data["choices"][0] or {}).get("finish_reason"),
            "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")}


def _stream_deepseek(prompt: str, num_predict: int | None = None, st: dict | None = None):
    """DeepSeek SSE 流（失败直接抛，由 _stream_llm 决定回退本地）"""
    _st = st if st is not None else {}
    if not config.CODER_API_KEY:
        raise RuntimeError(FALLBACK_NO_KEY)
    payload = {
        "model": config.CODER_MODEL,
        "messages": [{"role": "system", "content": prompt}],
        "temperature": 0.3,
        "stream": True,
        "thinking": {"type": "disabled"},
    }
    if num_predict:
        payload["max_tokens"] = num_predict
    req = urllib.request.Request(
        config.CODER_API_BASE.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {config.CODER_API_KEY}"},
    )
    gen_start = time.time()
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
                yield delta
    _st["latency_s"] = round(time.time() - gen_start, 2)
    _st["model"] = config.CODER_MODEL
    _st["eval_count"] = 0


def _stream_local(prompt: str, num_predict: int | None = None, st: dict | None = None):
    """本地 Ollama /api/chat 流"""
    _st = st if st is not None else {}
    payload = {
        "model": config.LLM_MODEL,
        "messages": [{"role": "system", "content": prompt}],
        "think": False,
        "stream": True,
        "keep_alive": "30m",
        "options": {
            "temperature": config.TEMPERATURE,
            "top_p": config.TOP_P,
            "num_ctx": config.NUM_CTX,
        },
    }
    if num_predict:
        payload["options"]["num_predict"] = num_predict
    req = urllib.request.Request(
        config.OLLAMA_HOST + "/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    gen_start = time.time()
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
                yield delta
    _st["latency_s"] = round(time.time() - gen_start, 2)
    _st["eval_count"] = (final_obj or {}).get("eval_count", 0)
    _st["model"] = config.LLM_MODEL


def _stream_llm(prompt: str, num_predict: int | None = None, provider: str = "local", stats: dict | None = None):
    """统一 LLM 流式：yield 文本 token，并把实际使用的 provider 写回 stats。
    provider=local → Ollama /api/chat 流；provider=deepseek → DeepSeek SSE。
    **优雅降级**：DeepSeek 未配置 Key / 连接失败 / 报错时自动改用本地模型（transparent），
    只有在该备选也不可用时才抛错；已出字的连接中断不做重放（避免重复答案）。
    stats 填充：eval_count/latency_s/model/provider/fallback/fallback_reason。
    """
    st = stats if stats is not None else {}
    if provider != "deepseek":
        st["provider"] = "local"
        st["fallback"] = False
        yield from _stream_local(prompt, num_predict, st)
        return

    if not deepseek_ready():
        st["provider"] = "local"
        st["fallback"] = True
        st["fallback_reason"] = FALLBACK_NO_KEY
        log.warning("[LLM] DeepSeek 不可用（%s），自动回退本地模型 %s", FALLBACK_NO_KEY, config.LLM_MODEL)
        yield from _stream_local(prompt, num_predict, st)
        return

    started = False
    try:
        for delta in _stream_deepseek(prompt, num_predict, st):
            started = True
            yield delta
        st["provider"] = "deepseek"
        st["fallback"] = False
        return
    except Exception as exc:  # noqa: BLE001 —— 任何云端异常都不让接口失败
        reason = _fallback_reason(exc)
        if started:
            # 已经吐字：不重放，追加提示后正常结束（保持 SSE 结构完整）
            st["provider"] = "deepseek"
            st["fallback"] = False
            st["interrupted"] = True
            st["fallback_reason"] = reason
            log.warning("[LLM] DeepSeek 连接中断（%s），保留已生成内容", reason)
            yield FALLBACK_INTERRUPT
            return
        log.warning("[LLM] DeepSeek 调用失败（%s），自动回退本地模型 %s", reason, config.LLM_MODEL)
    st["provider"] = "local"
    st["fallback"] = True
    st["fallback_reason"] = f"DeepSeek 调用失败（{reason}）"
    yield from _stream_local(prompt, num_predict, st)


def _chat_local(prompt: str, max_tokens: int | None = None) -> dict:
    """本地 Ollama 非流式直出"""
    payload = {
        "model": config.LLM_MODEL,
        "messages": [{"role": "system", "content": prompt}],
        "think": False,  # qwen3.5 混合推理模型：关闭思考模式，提升响应速度
        "stream": False,
        "keep_alive": "30m",  # 模型常驻，避免闲置 5 分钟后被卸载重载
        "options": {
            "temperature": config.TEMPERATURE,
            "top_p": config.TOP_P,
            "num_ctx": config.NUM_CTX,
        },
    }
    if max_tokens:
        payload["options"]["num_predict"] = max_tokens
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
        "model": config.LLM_MODEL,
    }


def call_llm(prompt: str, max_tokens: int | None = None, provider: str = "local",
             json_mode: bool = False) -> dict:
    """非流式 LLM 直出，返回值额外带 provider/fallback/fallback_reason。
    **优雅降级**：provider=deepseek 但未配置 Key 或调用失败 → 自动改用本地模型，
    接口仍然正常返回（不再抛 400/500）；只有本地模型也不可用时异常才会上抛。
    json_mode=True：要求严格 JSON 出参（仅 deepseek 生效；本地模型忽略该标志）。
    """
    if provider == "deepseek":
        if not deepseek_ready():
            log.warning("[LLM] DeepSeek 不可用（%s），自动回退本地模型 %s", FALLBACK_NO_KEY, config.LLM_MODEL)
            res = _chat_local(prompt, max_tokens)
            res.update({"provider": "local", "fallback": True,
                        "fallback_reason": FALLBACK_NO_KEY})
            return res
        try:
            res = _chat_deepseek(prompt, max_tokens, json_mode=json_mode)
            res.update({"provider": "deepseek", "fallback": False})
            return res
        except Exception as exc:  # noqa: BLE001
            reason = _fallback_reason(exc)
            log.warning("[LLM] DeepSeek 调用失败（%s），自动回退本地模型 %s", reason, config.LLM_MODEL)
            res = _chat_local(prompt, max_tokens)
            res.update({"provider": "local", "fallback": True,
                        "fallback_reason": f"DeepSeek 调用失败（{reason}）"})
            return res
    res = _chat_local(prompt, max_tokens)
    res.update({"provider": "local", "fallback": False})
    return res


def _fast_decision(query: str, general: list, tenant_hits: list, full_hits: list) -> dict:
    """速答档位决策（ask 与 stream 共用）：
    计算 同案包/处置方式/程序化可用性 + 证据强度 → 返回决策 dict。
    """
    cplx = fast_quality.complexity(query)
    case = None
    disposal = via = case_text = ""
    if cplx != "high":
        case = select_case(query, tenant_hits)
        if case:
            disposal = disease_map.norm_treatment(case["treatment"] or "")
            via, case_text = "tenant", case["text"]
            if not disposal:
                m = re.search(_DISPOSAL_PATTERNS[0], case["text"])
                disposal = _strip_tail(m.group(1)) if m else ""
        else:
            disposal, via, case_text = _extract_disposal(general, [], query=query)
    prog_ok, _reason = fast_quality.validate_disposal(
        disposal, query=query, source=via, case_text=case_text)
    ev = evidence.score(query, general, tenant_hits, full_hits, case=case, prog_ok=prog_ok, via=via)
    return {"cplx": cplx, "case": case, "disposal": disposal, "via": via,
            "case_text": case_text, "prog_ok": prog_ok, "ev": ev}


def _assemble_refuse(query: str) -> str:
    """零证据拒答引导：不硬答，明确告知并给下一步路径"""
    return (
        f"抱歉，当前租户已录入的资料中未检索到与「{query[:50]}」相关的养护案例或规范依据。\n\n"
        f"建议您：\n"
        f"① 在「租户管理」导入相关历史台账后重新提问；\n"
        f"② 切换「全量专家·详细」按通用规范回答；\n"
        f"③ 转专业养护人员咨询。\n\n"
        f"预估维修金额：待现场踏勘后确定\n\n{DISCLAIMER}"
    )


def ask(query: str, tenant_id: int | str, mode: str = "full", provider: str = "local") -> dict:
    """核心编排入口。mode: full=全量详细（LLM 组织方案）；fast=养护专家速答
    （优先程序化取处置方式+金额，秒回；抽不出处置方式时降级 LLM 限幅短答）
    provider: local=本地 qwen3（默认，原行为）；deepseek=DeepSeek 云端回答（仅替换 LLM 生成环节）"""
    # 集合名由服务端映射（tenant_id/code → collection），客户端不可指定
    from app import db
    tenant = db.get_tenant(tenant_id)
    tenant_collection = tenant["collection"] if tenant else f"collection_tenant_{tenant_id}"
    tenant_code = tenant["code"] if tenant else str(tenant_id)
    client = retrieval.get_client()
    retrieval.ensure_collection(client, tenant_collection)

    # ① 检索：fast 用三通道召回（录入必中），full 用常规三库
    t0 = time.time()
    if mode == "fast":
        general, tenant_hits, full_hits = retrieval.fast_search(client, tenant_collection, query)
    else:
        general, tenant_hits, full_hits = retrieval.triple_search(client, tenant_collection, query)
    search_latency = round(time.time() - t0, 2)

    # ② 程序化造价（唯一权威：租户历史面积单价优先 → 租户合同细目清单 → 公共清单兜底）
    price_context = _resolve_price_context(query, tenant_code)
    price_amount = _resolve_price_amount(query, tenant_hits, tenant_code)

    # ③ 速答模式：证据强度驱动的档位（zero 拒答 / weak·high→L3 / strong+程序化→L0/L1 / 其余 L2）
    if mode == "fast":
        dec = _fast_decision(query, general, tenant_hits, full_hits)
        base = {
            "tenant_id": tenant_id, "query": query,
            "search_latency_s": search_latency,
            "general_hits": general, "tenant_hits": tenant_hits, "full_hits": full_hits,
            "price_standard": price_context,
            "price_amount": price_amount["amount_text"],
            "price_source": price_amount.get("source", ""),
            "mode": "fast", "evidence": dec["ev"],
            "provider": provider,
            "search_note": retrieval.vector_note(),
        }
        # zero：已录入资料无任何相关命中 → 拒答引导（不调 LLM）
        if dec["ev"]["band"] == "zero":
            return {**base, "answer": _assemble_refuse(query),
                    "llm_latency_s": 0.0, "eval_tokens": 0, "model": "system",
                    "level": "refuse", "upgraded": True}
        # weak / high：依据不足不硬答；复杂问题直接详细 → L3 全量
        if dec["ev"]["band"] == "weak" or dec["cplx"] == "high":
            note = ""  # 速答不注入"依据提示"前缀（用户要求移除）
            prompt = build_prompt(query, general, tenant_hits, full_hits, price_context)
            llm_result = call_llm(prompt, provider=provider)
            answer = _assemble_answer(llm_result["content"], price_amount["amount_text"], note=note)
            return {**base, **_llm_meta(llm_result, provider), "answer": answer,
                    "llm_latency_s": llm_result["latency_s"], "eval_tokens": llm_result["eval_count"],
                    "model": llm_result.get("model", config.LLM_MODEL),
                    "level": "full", "upgraded": True}
        # strong + 程序化可用：L0/L1 秒回（方案与金额同源）
        if dec["prog_ok"]:
            level = "fast_l0" if dec["via"] == "tenant" else "fast_l1"
            answer = _assemble_fast(dec["disposal"], price_amount["amount_text"])
            return {**base, "answer": answer,
                    "llm_latency_s": 0.0, "eval_tokens": 0,
                    "model": "programmatic" if level == "fast_l0" else config.LLM_MODEL,
                    "level": level, "upgraded": False}
        # mid（或 strong 但无现成工艺句）：L2 LLM 限幅短答
        fallback = _fast_fallback_prompt(query, general, tenant_hits, full_hits)
        llm_result = call_llm(fallback, max_tokens=120, provider=provider)
        ok, disposal = fast_quality.validate_llm_short(llm_result["content"])
        if ok:
            answer = _assemble_fast(disposal, price_amount["amount_text"])
            return {**base, **_llm_meta(llm_result, provider), "answer": answer,
                    "llm_latency_s": llm_result["latency_s"], "eval_tokens": llm_result["eval_count"],
                    "model": llm_result.get("model", config.LLM_MODEL),
                    "level": "fast_l2", "upgraded": True}
        # 短答不合规 → L3 全量兜底
        prompt = build_prompt(query, general, tenant_hits, full_hits, price_context)
        llm_result = call_llm(prompt, provider=provider)
        answer = _assemble_answer(llm_result["content"], price_amount["amount_text"])
        return {**base, **_llm_meta(llm_result, provider), "answer": answer,
                "llm_latency_s": llm_result["latency_s"], "eval_tokens": llm_result["eval_count"],
                "model": llm_result.get("model", config.LLM_MODEL),
                "level": "full", "upgraded": True}

    # ④ 全量模式：LLM 组织完整方案
    prompt = build_prompt(query, general, tenant_hits, full_hits, price_context)
    llm_result = call_llm(prompt, provider=provider)

    # ⑤ 统一三段式组装（造价由程序决定，LLM 只出方案）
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
        "price_source": price_amount.get("source", ""),  # tenant_case / tenant / public / 空
        "answer": answer,
        "llm_latency_s": llm_result["latency_s"],
        "eval_tokens": llm_result["eval_count"],
        "model": llm_result.get("model", config.LLM_MODEL),
        "mode": "full",
        "level": "full", "upgraded": False,
        "search_note": retrieval.vector_note(),
        **_llm_meta(llm_result, provider),
    }


DISCLAIMER = "> 造价来自历史市场行情价格参考，不做为工程量结算依据。本方案仅供技术参考，最终处置方案需经现场检测和专业人员确认。"

# 速答 L0/L1 确定性结果缓存（同租户同问 TTL 300s；内存级，重启即清）
_FAST_CACHE: dict = {}


def _assemble_answer(plan_text: str, amount_text: str, note: str = "") -> str:
    """统一组装三段式回答（顺序固定，保证每次一致）：
    [可选依据提示]
    建议方案：{方案}
    预估维修金额：{程序金额 | 待现场踏勘后确定}
    {免责声明}
    步骤：清洗 LLM 输出中可能残留的金额行/免责声明/引用符号 → 保留方案 → 追加金额 → 追加免责声明
    """
    # 0. 可选依据提示（弱证据自动升级全量时告知，避免误导）
    head = f"> 依据提示：{note}\n\n" if note else ""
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
    # 空/无意义兜底：弱证据下 LLM 输出被清洗空时，不输出"..."这类废文案
    if not plan or plan in {"...", "……", "。。", "。", "…"} or len(plan) <= 2:
        plan = "暂无法给出具体处置方案（已录入资料支撑不足），建议现场踏勘核查后确定。"

    amount_line = f"预估维修金额：{amount_text}" if amount_text else "预估维修金额：待现场踏勘后确定"

    # 2. 组装（空行分隔 → 前端 marked 渲染为独立段落：方案 / 金额 / 免责声明）
    parts = [f"建议方案：{plan}", amount_line, DISCLAIMER]
    return head + "\n\n".join(parts)


def resolve_tenant_collection(tenant_id: int | str) -> str:
    """服务端解析租户集合名（复用 ask 的逻辑）"""
    from app import db
    tenant = db.get_tenant(tenant_id)
    return tenant["collection"] if tenant else f"collection_tenant_{tenant_id}"


def resolve_tenant_code(tenant_id: int | str) -> str:
    """服务端解析租户 code（细目清单按 code 归属；查不到则用入参兜底）"""
    from app import db
    tenant = db.get_tenant(tenant_id)
    return tenant["code"] if tenant else str(tenant_id)


def _done_stream(answer: str, price_amount: str, price_standard: str, eval_tokens: int,
                 llm_latency: float, model: str, level: str, upgraded: bool,
                 evidence=None, price_source: str = "",
                 provider: str = "local", fallback: bool = False, provider_note: str = "",
                 search_note: str | None = None) -> dict:
    """统一 done 事件（mode 派生自 level，兼容旧前端字段）
    provider/fallback/provider_note：实际使用的模型与自动降级说明（DeepSeek 不可用时为 local）
    search_note：检索通道降级说明（embedding 不可用时为"向量通道不可用"，默认自动读取当前状态）"""
    if search_note is None:
        search_note = retrieval.vector_note()
    return {
        "event": "done",
        "data": {
            "answer": answer,
            "price_amount": price_amount,
            "price_standard": price_standard,
            "price_source": price_source,
            "eval_tokens": eval_tokens,
            "llm_latency_s": llm_latency,
            "model": model,
            "mode": "full" if level == "full" else "fast",
            "level": level,
            "upgraded": upgraded,
            "evidence": evidence,
            "provider": provider,
            "fallback": fallback,
            "provider_note": provider_note,
            "search_note": search_note,
        },
    }


def _st_meta(st: dict, level: str, model: str) -> dict:
    """把流式 stats 里的 provider/回退状态翻译成 done 事件字段"""
    used = st.get("provider", "local")
    fb = bool(st.get("fallback"))
    if st.get("interrupted"):
        note = f"云端模型连接中断，已保留部分内容（{st.get('fallback_reason', '')}）"
    elif fb:
        note = f"DeepSeek 不可用，已自动改用本地模型（{st.get('fallback_reason', '')}）"
    else:
        note = ""
    if level in ("fast_l0", "fast_l1", "refuse"):
        # 程序化/规则结果不经过 LLM，provider 只作说明用
        used, fb = (model, False)
    return {"provider": used, "fallback": fb, "provider_note": note}


def _full_stream(query: str, general: list, tenant_hits: list, full_hits: list,
                 price_context: str, price_amount: dict, upgraded: bool = False,
                 note: str = "", evidence=None, provider: str = "local"):
    """全量模式流式：完整 prompt → LLM 流式 → 三段式组装。速答 L3 复用此生成器。
    provider: local|deepseek（只影响 LLM 生成环节，档位/组装逻辑不变）"""
    prompt = build_prompt(query, general, tenant_hits, full_hits, price_context)
    chunks = []
    st: dict = {}
    for delta in _stream_llm(prompt, num_predict=None, provider=provider, stats=st):
        chunks.append(delta)
        yield {"event": "token", "data": delta}
    llm_latency = st.get("latency_s", 0.0)
    model = st.get("model", config.LLM_MODEL)
    full_answer = _assemble_answer("".join(chunks), price_amount["amount_text"], note=note)
    yield _done_stream(full_answer, price_amount["amount_text"], price_context,
                       st.get("eval_count", 0), llm_latency,
                       model, "full", upgraded, evidence=evidence,
                       price_source=price_amount.get("source", ""),
                       **_st_meta(st, "full", model))


def _fast_stream(query: str, general: list, tenant_hits: list, full_hits: list,
                 price_context: str, price_amount: dict, provider: str = "local"):
    """速答流式（证据强度驱动）：
    zero → 拒答引导；weak/high → L3 全量（注明依据不足）；
    strong+程序化 → L0/L1 秒回；其余 → L2 短答，不合格 → L3。
    """
    amount_text = price_amount["amount_text"]
    dec = _fast_decision(query, general, tenant_hits, full_hits)
    ev = dec["ev"]

    # zero：已录入资料无任何相关命中 → 拒答引导（不调 LLM）
    if ev["band"] == "zero":
        answer = _assemble_refuse(query)
        yield {"event": "token", "data": answer}
        yield _done_stream(answer, amount_text, price_context, 0, 0.0, "system", "refuse", True,
                           evidence=ev, price_source=price_amount.get("source", ""),
                           **_st_meta({}, "refuse", "system"))
        return

    # weak / high：依据不足不硬答 / 复杂问题直接详细 → L3 全量
    if ev["band"] == "weak" or dec["cplx"] == "high":
        note = ""  # 速答不注入"依据提示"前缀（用户要求移除）
        yield from _full_stream(query, general, tenant_hits, full_hits, price_context, price_amount,
                                upgraded=True, note=note, evidence=ev, provider=provider)
        return

    # strong + 程序化可用：L0/L1 秒回
    if dec["prog_ok"]:
        level = "fast_l0" if dec["via"] == "tenant" else "fast_l1"
        answer = _assemble_fast(dec["disposal"], amount_text)
        lvl_model = "programmatic" if level == "fast_l0" else config.LLM_MODEL
        yield {"event": "token", "data": answer}
        yield _done_stream(answer, amount_text, price_context, 0, 0.0,
                           lvl_model, level, False, evidence=ev,
                           price_source=price_amount.get("source", ""),
                           **_st_meta({}, level, lvl_model))
        return

    # ---- L2：LLM 限幅短答（处置一句+要点；provider 生效）----
    fallback = _fast_fallback_prompt(query, general, tenant_hits, full_hits)
    chunks = []
    st: dict = {}
    for delta in _stream_llm(fallback, num_predict=120, provider=provider, stats=st):
        chunks.append(delta)
        yield {"event": "token", "data": delta}
    llm_latency = st.get("latency_s", 0.0)
    model = st.get("model", config.LLM_MODEL)
    ok, disposal = fast_quality.validate_llm_short("".join(chunks))
    if ok:
        answer = _assemble_fast(disposal, amount_text)
        yield {"event": "token", "data": answer}
        yield _done_stream(answer, amount_text, price_context, 0, llm_latency,
                           model, "fast_l2", True, evidence=ev,
                           price_source=price_amount.get("source", ""),
                           **_st_meta(st, "fast_l2", model))
        return

    # ---- L3：短答不合规 → 自动转全量详细 ----
    yield from _full_stream(query, general, tenant_hits, full_hits, price_context, price_amount,
                            upgraded=True, provider=provider)


def ask_stream(query: str, tenant_id: int | str, mode: str = "full", provider: str = "local"):
    """SSE 流式编排：yield 事件 dict（search / token / done）
    mode=fast：程序化处置方式+金额直接返回（秒回）；抽不出处置方式 → LLM 限幅短答（流式）
    mode=full：现状完整方案（流式）"""
    tenant_collection = resolve_tenant_collection(tenant_id)
    tenant_code = resolve_tenant_code(tenant_id)
    client = retrieval.get_client()
    retrieval.ensure_collection(client, tenant_collection)

    # ① 检索：fast 用三通道召回（录入必中），full 用常规三库（同步完成，先发给前端）
    t0 = time.time()
    if mode == "fast":
        general, tenant_hits, full_hits = retrieval.fast_search(client, tenant_collection, query)
    else:
        general, tenant_hits, full_hits = retrieval.triple_search(client, tenant_collection, query)
    search_latency = round(time.time() - t0, 2)

    # ② 细目清单标准价上下文（租户清单优先，未命中回退公共清单）
    price_context = _resolve_price_context(query, tenant_code)
    price_amount = _resolve_price_amount(query, tenant_hits, tenant_code)
    # 实际生效的 provider：请求 deepseek 但没配 Key → 直接按本地模型走（不再报错断流）
    eff = "deepseek" if (provider == "deepseek" and deepseek_ready()) else "local"
    fb_note = "" if eff == provider else f"DeepSeek 不可用，已自动改用本地模型（{FALLBACK_NO_KEY}）"
    yield {
        "event": "search",
        "data": {
            "general_hits": general,
            "tenant_hits": tenant_hits,
            "full_hits": full_hits,
            "price_standard": price_context,
            "price_source": price_amount.get("source", ""),
            "search_latency_s": search_latency,
            "model": config.CODER_MODEL if eff == "deepseek" else config.LLM_MODEL,
            "mode": mode,
            "provider": eff,
            "requested_provider": provider,
            "fallback": eff != provider,
            "provider_note": fb_note,
            "search_note": retrieval.vector_note(),
        },
    }


    # ---- 速答模式：L0→L3 自动梯级（L0/L1 确定性结果 5 分钟缓存，秒回）----
    if mode == "fast":
        cache_key = (tenant_collection, query, eff)
        hit = _FAST_CACHE.get(cache_key)
        if hit and hit["expire"] > time.time():
            for ev in hit["events"]:
                yield ev
            return
        events = []
        for ev in _fast_stream(query, general, tenant_hits, full_hits, price_context, price_amount,
                               provider=provider):
            events.append(ev)
            yield ev
        done = next((e["data"] for e in events if e["event"] == "done"), {})
        if done.get("level") in ("fast_l0", "fast_l1"):
            _FAST_CACHE[cache_key] = {"expire": time.time() + 300, "events": events}
        return

    # ③ 全量模式：流式调用 LLM（provider 生效）
    yield from _full_stream(query, general, tenant_hits, full_hits, price_context, price_amount,
                            upgraded=False, provider=provider)


# ============================================================
# 速答模式（养护专家）：程序化处置方式 + 程序金额，秒回
# ============================================================

_DISPOSAL_PATTERNS = [
    # 租户台账案例：处置方式：开槽灌缝+薄层罩面
    r"处置\s*方式\s*[：:]\s*([^，,。;；、\n]{1,40})",
    r"处治\s*方式\s*[：:]\s*([^，,。;；、\n]{1,40})",
    r"养护\s*方式\s*[：:]\s*([^，,。;；、\n]{1,40})",
    # 通用知识正文：…宜采用开槽灌缝工艺进行处治…
    # 惰性 group + 显式消费工艺后缀 + 句末/标点尾断言（防止取 2 字即停的残词）
    r"宜采用([^，,。;；、\n]{2,28}?)(?:工艺|材料)?(?:进行|予以|处治|修复|处理|养护)?(?=[，,。;；、\n]|$)",
    r"采用([^，,。;；、\n]{2,28}?)(?:工艺|材料)?(?:进行|予以)?(?:处治|修复|处理)?(?=[，,。;；、\n]|$)",
]


_TAIL_STRIP = re.compile(r"(?:工艺|材料|工作)?(?:进行|予以|处治|修复|处理|养护)$")


def _strip_tail(text: str) -> str:
    """剥离处置方式尾部的工艺缀词（…工艺进行处治 → …），最多剥 2 轮"""
    t = (text or "").strip()
    for _ in range(2):
        nxt = _TAIL_STRIP.sub("", t)
        if nxt == t:
            break
        t = nxt
    return t.strip()


def _extract_disposal(general: list, tenant_hits: list, query: str = "") -> tuple:
    """从检索命中中提取"处置方式"一句话。
    返回 (处置方式文本, 来源标记 tenant|general|'', 来源原文 case_text)。
    只信任明确写出的处置/工艺句（租户台账"处置方式："列、正文"宜采用/采用…工艺"句），
    标题/病害描述等不构成处置方式，一律不抓——抓不到就交给 LLM 限幅短答。
    租户案例按"与问题同病"过滤：不同病害的案例跳过（防坑槽问拿沉陷案例的处置方式）。
    """
    qd = fast_quality.disease_of(query) if query else ""
    # 1) 租户历史案例（最贴合：Excel 台账里的真实处置方式）
    for h in tenant_hits[:6]:
        t = h.get("text", "")
        cd = fast_quality.disease_of(t)
        if qd and cd and qd != cd:
            continue  # 病种不一致，看下一个案例
        for pat in _DISPOSAL_PATTERNS:
            m = re.search(pat, t)
            if m and m.group(1).strip():
                return _strip_tail(m.group(1)), "tenant", t
    # 2) 通用知识正文中的工艺句
    for h in general[:6]:
        t = h.get("text", "")
        for pat in _DISPOSAL_PATTERNS:
            m = re.search(pat, t)
            if m and m.group(1).strip():
                return _strip_tail(m.group(1)), "general", t
    return "", "", ""


def _clean_fast_text(text: str) -> str:
    """清洗 LLM 短答：只保留一句处置方式（去编号/金额/免责/多余标点）"""
    t = (text or "").strip()
    if not t:
        return ""
    # 去掉 LLM 违规输出的前缀/金额/免责
    t = re.sub(r"^建议方案[:：]\s*", "", t)
    t = re.sub(r"^.*预估维修金额[:：][^\n]*$", "", t, flags=re.MULTILINE)
    t = re.sub(r"^>?\s*造价来自[^\n]*$", "", t, flags=re.MULTILINE)
    t = re.sub(r"[，,。;；\s]*[\d.]+\s*元[^，,。;；\n]*", "", t)
    t = t.replace(">", "").strip()
    t = re.sub(r"\s+", "", t)          # 中文不留空格
    t = re.sub(r"\n+", "", t)
    t = t.strip("，,。;；:：-—")
    return t[:40]  # 硬截断，保证短答


def _fast_fallback_prompt(query: str, general: list, tenant_hits: list, full_hits: list | None) -> str:
    """降级短答 prompt：只要求一句话处置方式（≤30字），金额/免责由程序统一追加"""
    def fmt(items):
        if not items:
            return "（无匹配）"
        return "\n".join(f"- [{it['score']:.2f}] {it['text'][:120]}" for it in items[:4])
    return (
        "你是市政道路养护专家。请根据检索资料，用一句话直接给出处置方式"
        "（不超过30字，工艺名之间用+连接，如：开槽灌缝+薄层罩面）。\n"
        "不要解释、不要输出金额、不要输出免责声明、不要多余标点。\n\n"
        "【本租户历史工程案例】\n" + fmt(tenant_hits) + "\n\n"
        "【通用养护规范】\n" + fmt(general) + "\n\n"
        "【规范全文】\n" + fmt(full_hits or []) + "\n\n"
        f"用户提问：{query}\n处置方式："
    )


def _assemble_fast(disposal: str, amount_text: str) -> str:
    """速答三段式：建议方案(一句话) / 预估维修金额 / 免责声明（与全量同尾款）"""
    plan = _clean_fast_text(disposal) or "待现场踏勘后确定"
    amount_line = f"预估维修金额：{amount_text}" if amount_text else "预估维修金额：待现场踏勘后确定"
    return f"建议方案：{plan}\n\n{amount_line}\n\n{DISCLAIMER}"
