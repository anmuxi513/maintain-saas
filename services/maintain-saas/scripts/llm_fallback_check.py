# -*- coding: utf-8 -*-
"""LLM 优雅降级验收脚本（宿主机 / 生产容器内均可运行）。

用途：验证"DeepSeek 不可用（无 Key / 调用失败）时自动改用本地模型，接口不失败"。
用法：
    宿主机（本地 Ollama 11434 在跑）：
        python services\\maintain-saas\\scripts\\llm_fallback_check.py
    生产容器内（变量从 env 文件加载）：
        docker cp services/maintain-saas/scripts/llm_fallback_check.py maintain-ubuntu:/tmp/
        docker exec maintain-ubuntu bash -c "set -a; . /opt/maintain/secret.env; . /opt/maintain/env.prod; set +a; /opt/py312/bin/python /tmp/llm_fallback_check.py"

退出码：0 = 全部通过；1 = 有失败项。
注：脚本只依赖标准库 + 被测模块，兼容生产当前版本（不含 provider 展示字段的旧版也会正常跑）。
"""
import os
import sys
import urllib.error

# 自适应定位 app 包：仓库内(services/maintain-saas) 或 容器内(/opt/maintain/maintain-saas)
HERE = os.path.dirname(os.path.abspath(__file__))
CANDIDATES = [
    os.path.abspath(os.path.join(HERE, "..")),                                     # services/maintain-saas
    os.path.abspath(os.path.join(HERE, "..", "services", "maintain-saas")),        # 仓库根下
    "/opt/maintain/maintain-saas",                                                 # 生产容器
]
for _c in CANDIDATES:
    if os.path.isfile(os.path.join(_c, "app", "config.py")):
        sys.path.insert(0, _c)
        break
else:
    print("找不到 app 包（app/config.py），请检查运行位置")
    sys.exit(1)

from app import config                      # noqa: E402
from app.services import ask_pipeline as ap  # noqa: E402

REAL_KEY = config.CODER_API_KEY
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(f"{name} :: {detail}")
    print(("  [OK]   " if cond else "  [FAIL] ") + name + ((" :: " + str(detail)) if detail else ""))


def _boom():
    raise urllib.error.URLError("simulated network down")


def t1_call_no_key():
    print("\n[1] call_llm 无 Key -> 本地模型")
    config.CODER_API_KEY = ""
    r = ap.call_llm("只回答一个词：天空的颜色", max_tokens=16, provider="deepseek")
    check("provider=local", r.get("provider") == "local", r.get("provider"))
    check("fallback=True", r.get("fallback") is True)
    check("有回答内容", bool((r.get("content") or "").strip()), repr((r.get("content") or "")[:40]))
    check("model 为本地模型", r.get("model") == config.LLM_MODEL, r.get("model"))


def t2_call_error():
    print("\n[2] call_llm DeepSeek 报错 -> 本地模型")
    config.CODER_API_KEY = REAL_KEY or "sk-dummy"
    orig = ap._chat_deepseek
    ap._chat_deepseek = lambda *a, **k: _boom()
    try:
        r = ap.call_llm("只回答一个词：1+1 的结果", max_tokens=16, provider="deepseek")
    finally:
        ap._chat_deepseek = orig
        config.CODER_API_KEY = ""
    check("provider=local", r.get("provider") == "local", r.get("provider"))
    check("fallback=True", r.get("fallback") is True)
    check("原因含 DeepSeek 调用失败", "DeepSeek 调用失败" in (r.get("fallback_reason") or ""),
          str(r.get("fallback_reason"))[:90])
    check("有回答内容", bool((r.get("content") or "").strip()))


def t3_stream_no_key():
    print("\n[3] _stream_llm 无 Key -> 本地流")
    config.CODER_API_KEY = ""
    st = {}
    toks = list(ap._stream_llm("只回答一个词：太阳从哪边升起", num_predict=16,
                               provider="deepseek", stats=st))
    check("有 token", bool("".join(toks).strip()), repr("".join(toks)[:40]))
    check("stats.provider=local", st.get("provider") == "local", st.get("provider"))
    check("stats.fallback=True", st.get("fallback") is True)
    check("stats.model 为本地", st.get("model") == config.LLM_MODEL, st.get("model"))


def t4_full_stream_sse():
    print("\n[4] _full_stream 无 Key -> SSE 事件完整（token + done）")
    config.CODER_API_KEY = ""
    pa = {"amount_text": "", "source": ""}
    evs = list(ap._full_stream("路面坑槽如何处置", [], [], [], "", pa, provider="deepseek"))
    kinds = [e["event"] for e in evs]
    done = next((e["data"] for e in evs if e["event"] == "done"), {})
    check("有 token 事件", "token" in kinds, str(kinds[:3]))
    check("有 done 事件", "done" in kinds)
    check("answer 已三段式组装", "建议方案：" in (done.get("answer") or ""))
    # 新版代码才会带 provider/fallback 展示字段（生产旧版无，跳过不断言）
    if "provider" in done:
        check("done.provider=local", done.get("provider") == "local", done.get("provider"))
        check("done.fallback=True", done.get("fallback") is True)
        check("done.provider_note 含本地模型提示", "本地模型" in (done.get("provider_note") or ""),
              str(done.get("provider_note"))[:80])


def t5_normal_local():
    print("\n[5] provider=local 回归（不应出现 fallback）")
    config.CODER_API_KEY = ""
    r = ap.call_llm("只回答一个词：水的化学式", max_tokens=16, provider="local")
    check("provider=local", r.get("provider") == "local", r.get("provider"))
    check("fallback=False", r.get("fallback") is False)


if __name__ == "__main__":
    print(f"app 路径: {sys.path[0]}")
    print(f"Ollama: {config.OLLAMA_HOST} | LLM: {config.LLM_MODEL} | Key 是否配置: {bool(REAL_KEY)}")
    for fn in (t1_call_no_key, t2_call_error, t3_stream_no_key, t4_full_stream_sse, t5_normal_local):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            check(fn.__name__ + " 未抛异常", False, f"{type(e).__name__}: {e}")
    config.CODER_API_KEY = REAL_KEY
    print(f"\n===== 通过 {len(PASS)} / 失败 {len(FAIL)} =====")
    for f in FAIL:
        print("  FAIL " + f)
    sys.exit(1 if FAIL else 0)
