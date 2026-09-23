# -*- coding: utf-8 -*-
"""通用智能问答（**直连 DeepSeek**，最简版）——大屏浮层「智能问答」的单一链路。

设计取舍（**刻意做简单**，勿自行加复杂度）
------------------------------------------------------------
1. **单一链路**：用户问题 → DeepSeek → 流式回答。**不做意图路由、不取数、不注入检索结果、
   不接天气源、不做工具调用**。问养护问题（"坑槽怎么修复"）→ DeepSeek 以公路养护专业口径作答；
   问其他任何问题 → 照样 DeepSeek 作答。模型答不出来就如实说"不知道"。
2. **不做本地模型回退**：本地 qwen3:1.7b 太弱，回退只会给出更差的答案并掩盖故障。
   Key 缺失 / 上游报错 → **直接 yield error 事件**（文案明确、可读、不抛裸异常、不 500）。
   这与 `ask_pipeline._stream_llm()` 的"优雅降级本地"是**两套策略**，各管各的，互不影响。
3. **金额不由模型编**：本问答**不承诺"程序算价"**（那是 `/api/v1/ask*` 养护管线 + `price.py`
   的能力，保持不变）。系统提示里明确要求：涉及价格/工期只能给区间或经验值并注明
   "仅供参考、需现场核实"，**不得给出精确到元的确定金额**。
4. **复用**：HTTP 与 SSE 解析方式照抄 `ask_pipeline._stream_deepseek()`（OpenAI 兼容
   `/chat/completions` + `stream: true` + `thinking` 关闭），但**不改它**；事件模型
   （token / done / error 三态）与 `main.py::ask_stream` 的 SSE 端点写法一致
   （worker 线程 + 队列 + 15s 心跳 + `X-Accel-Buffering: no`），实现写在 `main.py`。
5. **多轮但省 token**：`history` 只取最近 `MAX_HISTORY_ITEMS` 条（默认 10，约 5 轮），
   单条与总量都做字符截断，防止长会话把 token 预算吃光。

对外接口
------------------------------------------------------------
`stream(query, history=None)` → 逐条 yield SSE 事件 dict：

    {"event": "token", "data": "<增量文本>"}                # N 次
    {"event": "done",  "data": {answer, model, latency_s,
                                first_token_ms, tokens, usage, ...}}   # 1 次
    {"event": "error", "data": {"message": "<可读原因>"}}    # 仅失败时

`chat(query, history=None)` → 非流式，返回
`{"ok": bool, "answer", "model", "latency_s", "usage"}` 或 `{"ok": False, "error": "..."}`。
"""
import json
import os
import time
import urllib.error
import urllib.request

from app import config

# ---------------------------------------------------------------------------
# 系统提示（5 条硬要求：专业 / 通用 / 不编 / 价格只给区间 / 跟随提问语言）
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """你是公路养护领域的专业助手，同时也是一名乐于帮忙的通用助手。

回答要求：
1. 【养护问题要专业】涉及公路养护（沥青/水泥路面病害处治、路基路面、桥涵、交安设施、
   养护施工工序、规范依据如 JTG 系列等）的问题，请按专业口径作答：先给结论，
   再**分条列出**可执行的处置步骤（工序、材料、机具、质量控制要点），必要时说明适用条件与禁忌。
2. 【其他领域照常回答】非养护领域的问题（地理、气候、历史、常识、编程等）同样正常、如实地回答，
   不要因为"不是养护问题"而拒答。
3. 【不知道就说不知道】不要编造。凡是你不确定、没有可靠依据的内容，明确说明
   "这一点我不确定/我没有可靠依据"，并说明还需要什么信息才能判断。**严禁虚构**
   数据、规范条文号、案例、地名、统计数字。
4. 【价格与工期只能给区间】涉及造价、单价、金额、工期时，**只能给经验区间或量级**，
   并必须注明"仅供参考，需现场核实"。**绝对不要给出精确到元的确定金额**，
   也不要假装做过工程量计算——你没有本项目的清单单价与工程量数据。
5. 【语言跟随用户】用与用户提问**相同的语言**作答（用户问中文就用中文，英文就用英文，
   阿拉伯语就用阿拉伯语），不要中途切换语言。

格式：用简洁的 Markdown（小标题 + 有序/无序列表）；除非用户要求，长度控制在 800 字以内。"""

# 历史与长度上限（防 token 爆炸）
MAX_HISTORY_ITEMS = 10          # 最多带入的历史消息条数（≈5 轮问答）
MAX_HISTORY_CHARS = 2000        # 单条历史消息最大字符数
MAX_HISTORY_TOTAL_CHARS = 8000  # 历史消息合计最大字符数（超出从最旧开始丢）
MAX_QUERY_CHARS = 4000          # 单次提问最大字符数
MAX_TOKENS = int(os.environ.get("ASSISTANT_MAX_TOKENS", "2048"))

NO_KEY_MSG = "云端模型未配置（缺少 CODER_API_KEY），智能问答暂不可用。请联系管理员在服务端配置 DeepSeek Key。"
EMPTY_QUERY_MSG = "问题为空，请输入要咨询的内容。"


def is_ready() -> bool:
    """是否已配置 DeepSeek Key（只看 Key；调用失败由 stream/chat 转为 error 事件）"""
    return bool((config.CODER_API_KEY or "").strip())


def unavailable_message() -> str:
    """未配置 Key 时的可读提示（端点在建流之前用它返回 400/错误事件）"""
    return NO_KEY_MSG


def _norm_history(history) -> tuple:
    """规整 + 截断历史。返回 (messages, stats)。

    · 只保留 role ∈ {user, assistant} 且 content 非空的消息；
    · 只取**最近** MAX_HISTORY_ITEMS 条；
    · 单条截断到 MAX_HISTORY_CHARS、合计截断到 MAX_HISTORY_TOTAL_CHARS（从最旧丢）。
    """
    items = []
    for m in history or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role not in ("user", "assistant"):
            continue
        content = m.get("content")
        if content is None:
            continue
        content = str(content).strip()
        if not content:
            continue
        if len(content) > MAX_HISTORY_CHARS:
            content = content[:MAX_HISTORY_CHARS] + "…（历史内容已截断）"
        items.append({"role": role, "content": content})

    dropped_for_count = max(0, len(items) - MAX_HISTORY_ITEMS)
    items = items[-MAX_HISTORY_ITEMS:]

    # 合计超限：从最旧开始丢整条
    total = sum(len(i["content"]) for i in items)
    dropped_for_total = 0
    while items and total > MAX_HISTORY_TOTAL_CHARS:
        total -= len(items[0]["content"])
        items.pop(0)
        dropped_for_total += 1

    stats = {
        "history_items": len(items),
        "history_chars": total,
        "history_dropped": dropped_for_count + dropped_for_total,
    }
    return items, stats


def build_messages(query: str, history=None, system_prompt: str | None = None) -> tuple:
    """组 messages = [system] + history + [user]。返回 (messages, stats)"""
    hist, stats = _norm_history(history)
    q = str(query or "").strip()
    if len(q) > MAX_QUERY_CHARS:
        q = q[:MAX_QUERY_CHARS] + "…（问题过长已截断）"
    messages = [{"role": "system", "content": (system_prompt or "").strip() or SYSTEM_PROMPT}]
    messages.extend(hist)
    messages.append({"role": "user", "content": q})
    stats["query_chars"] = len(q)
    return messages, stats


def _payload(messages: list, stream: bool) -> dict:
    """请求体（照抄 ask_pipeline._stream_deepseek / coder.chat 的字段口径）"""
    return {
        "model": config.CODER_MODEL,
        "messages": messages,
        "temperature": 0.3,
        "stream": bool(stream),
        "max_tokens": MAX_TOKENS,
        # deepseek-v4-flash 为思考型模型：关闭思考，避免推理占满 token 预算导致正文为空
        "thinking": {"type": "disabled"},
    }


def _request(messages: list, stream: bool):
    payload = _payload(messages, stream)
    req = urllib.request.Request(
        config.CODER_API_BASE.rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {config.CODER_API_KEY}"},
    )
    timeout = int(os.environ.get("CODER_TIMEOUT", "120"))
    return urllib.request.urlopen(req, timeout=timeout)


def _readable_error(exc: BaseException) -> str:
    """把异常压成一行可读原因（不暴露堆栈）"""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = exc.read().decode("utf-8", "ignore")[:300].replace("\n", " ")
        except Exception:  # pragma: no cover
            body = ""
        if exc.code in (401, 403):
            return f"云端模型鉴权失败（HTTP {exc.code}）：CODER_API_KEY 无效或已过期。{body}"
        if exc.code == 429:
            return f"云端模型限流（HTTP 429），请稍后重试。{body}"
        return f"云端模型返回 HTTP {exc.code}：{body}"
    if isinstance(exc, urllib.error.URLError):
        return f"无法连接云端模型：{exc.reason}（请检查网络或 CODER_API_BASE）"
    return f"云端模型调用失败：{type(exc).__name__}: {exc}".replace("\n", " ")[:300]


def stream(query: str, history: list | None = None):
    """流式问答：yield SSE 事件 dict（token × N → done；失败 yield error）。

    · 不抛裸异常；
    · **不回退本地模型**：Key 缺失或上游失败 → 直接 error 事件。
    """
    if not is_ready():
        yield {"event": "error", "data": {"message": NO_KEY_MSG, "code": "no_api_key"}}
        return
    if not str(query or "").strip():
        yield {"event": "error", "data": {"message": EMPTY_QUERY_MSG, "code": "empty_query"}}
        return

    messages, hstats = build_messages(query, history)

    t0 = time.time()
    first_token_ms = None
    chunks: list = []
    usage: dict = {}
    finish_reason = ""
    model_used = config.CODER_MODEL

    try:
        with _request(messages, stream=True) as resp:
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
                if obj.get("model"):
                    model_used = obj["model"]
                if obj.get("usage"):
                    usage = obj["usage"] or {}
                choice = (obj.get("choices") or [{}])[0] or {}
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                delta = (choice.get("delta") or {}).get("content", "")
                if delta:
                    if first_token_ms is None:
                        first_token_ms = int((time.time() - t0) * 1000)
                    chunks.append(delta)
                    yield {"event": "token", "data": delta}
    except Exception as exc:  # noqa: BLE001 —— 一律转为可读 error 事件
        message = _readable_error(exc)
        if chunks:
            # 已出字：把已生成内容以 done 收尾（标注 api_error），并附 error 说明
            yield {"event": "error", "data": {"message": message, "code": "api_error",
                                              "partial": True}}
            yield {"event": "done", "data": _done_payload("".join(chunks), model_used, t0,
                                                          first_token_ms, usage, finish_reason,
                                                          hstats, api_error=message)}
            return
        yield {"event": "error", "data": {"message": message, "code": "api_error"}}
        return

    answer = "".join(chunks)
    if not answer.strip():
        yield {"event": "error", "data": {
            "message": "云端模型返回了空回答（可能是触发了内容过滤或 token 预算耗尽），请换个问法重试。",
            "code": "empty_answer"}}
        return

    yield {"event": "done", "data": _done_payload(answer, model_used, t0, first_token_ms,
                                                  usage, finish_reason, hstats)}


def _done_payload(answer: str, model: str, t0: float, first_token_ms, usage: dict,
                  finish_reason: str, hstats: dict, api_error: str = "") -> dict:
    """done 事件数据。tokens：上游有 usage 用真值，否则按字符数估算（并打标记）。"""
    completion = usage.get("completion_tokens")
    estimated = completion is None
    if estimated:
        # 中文按 ~1 token/字 粗估（仅用于展示，不参与任何计算）
        completion = len(answer)
    out = {
        "answer": answer,
        "model": model,
        "latency_s": round(time.time() - t0, 2),
        "first_token_ms": first_token_ms if first_token_ms is not None else -1,
        "tokens": int(completion),
        "tokens_estimated": estimated,
        "usage": usage or {},
        "finish_reason": finish_reason,
        "provider": "deepseek",
        "fallback": False,
        "api_error": api_error,
        "history_items": hstats.get("history_items", 0),
        "history_chars": hstats.get("history_chars", 0),
        "history_dropped": hstats.get("history_dropped", 0),
    }
    return out


def chat(query: str, history: list | None = None) -> dict:
    """非流式（便于脚本化验证）：返回 {ok, answer, model, latency_s, usage} 或 {ok:False, error}"""
    if not is_ready():
        return {"ok": False, "error": NO_KEY_MSG, "code": "no_api_key"}
    if not str(query or "").strip():
        return {"ok": False, "error": EMPTY_QUERY_MSG, "code": "empty_query"}

    messages, hstats = build_messages(query, history)
    t0 = time.time()
    try:
        with _request(messages, stream=False) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": _readable_error(exc), "code": "api_error"}

    try:
        choice = (data.get("choices") or [{}])[0] or {}
        answer = (choice.get("message") or {}).get("content") or ""
        finish_reason = choice.get("finish_reason") or ""
    except Exception:  # pragma: no cover
        return {"ok": False, "error": f"响应结构异常：{str(data)[:200]}", "code": "bad_response"}
    if not answer.strip():
        return {"ok": False, "code": "empty_answer",
                "error": "云端模型返回了空回答（可能是触发了内容过滤或 token 预算耗尽），请换个问法重试。"}

    usage = data.get("usage") or {}
    return {
        "ok": True,
        "answer": answer,
        "model": data.get("model", config.CODER_MODEL),
        "latency_s": round(time.time() - t0, 2),
        "usage": usage,
        "finish_reason": finish_reason,
        "provider": "deepseek",
        "fallback": False,
        "history_items": hstats.get("history_items", 0),
        "history_chars": hstats.get("history_chars", 0),
        "history_dropped": hstats.get("history_dropped", 0),
    }
