# -*- coding: utf-8 -*-
"""
最小 RAG 链路验证脚本（CPU 模式）
1) 检查 Ollama 服务
2) 测试 embedding（bge-m3）：中文句子 -> 向量，检查维度
3) 测试 LLM 对话（qwen3.5）：中文问答，实测 tokens/秒
4) 模拟 RAG 检索：把 3 条"养护案例"文本向量化，再用查询向量做余弦相似度检索
"""
import json, time, sys, os, urllib.request

BASE = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
EMB_MODEL = "bge-m3"
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen3.5:4b")

def api(path, payload=None, method=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read().decode("utf-8"))

def check_service():
    try:
        info = api("/api/tags", method="GET")
        models = [m["name"] for m in info.get("models", [])]
        print("[1] Ollama 服务正常，已安装模型:", models)
        return models
    except Exception as e:
        print("[1] FAIL Ollama 服务不可达:", e)
        return None

def test_embedding(models):
    if not any(EMB_MODEL in m for m in models):
        print(f"[2] 跳过 embedding 测试：{EMB_MODEL} 未安装")
        return None
    t0 = time.time()
    resp = api("/api/embed", {"model": EMB_MODEL, "input": "沥青路面出现龟裂病害，裂缝宽度3mm，应如何养护处置？"})
    dt = time.time() - t0
    vec = resp["embeddings"][0]
    print(f"[2] embedding OK: 维度={len(vec)} 耗时={dt:.2f}s")
    return vec

def test_chat(models):
    if not any(LLM_MODEL in m for m in models):
        print(f"[3] 跳过 chat 测试：{LLM_MODEL} 未安装")
        return
    prompt = "你是市政道路养护专家。请用一句话说明沥青路面轻微龟裂的养护处置建议。"
    t0 = time.time()
    resp = api("/api/chat", {"model": LLM_MODEL, "messages": [{"role": "user", "content": prompt}],
                             "stream": False, "options": {"temperature": 0.3}})
    dt = time.time() - t0
    text = resp.get("message", {}).get("content", "")
    evals = resp.get("eval_count", 0)
    speed = evals / dt if dt > 0 else 0
    print(f"[3] chat OK: 首包+生成共 {dt:.1f}s, 生成 {evals} tokens, 约 {speed:.1f} tok/s")
    print("    回答预览:", text[:120].replace("\n", " "))

def test_rag_sim():
    # 3 条模拟的租户养护台账案例
    cases = [
        "项目A-2024: 沥青路面龟裂(轻)，面积120m²，处置方式：裂缝灌缝+封层，单价8元/m²，总价960元，备注：夏季施工",
        "项目B-2023: 水泥路面坑槽(中)，面积35m²，处置方式：局部换板，单价180元/m²，总价6300元，备注：交通疏导费用另计",
        "项目C-2024: 沥青路面沉陷(重)，面积200m²，处置方式：铣刨重铺，单价95元/m²，总价19000元，备注：含基层处理",
    ]
    query = "我们有一段沥青路面出现了坑槽病害，大概40平方，想了解处理方案和大概造价"
    try:
        t0 = time.time()
        case_vecs = api("/api/embed", {"model": EMB_MODEL, "input": cases})["embeddings"]
        q_vec = api("/api/embed", {"model": EMB_MODEL, "input": [query]})["embeddings"][0]
        dt = time.time() - t0
        import math
        def cos(a, b):
            dot = sum(x * y for x, y in zip(a, b))
            na = math.sqrt(sum(x * x for x in a)); nb = math.sqrt(sum(y * y for y in b))
            return dot / (na * nb) if na and nb else 0
        scores = sorted(((cos(q_vec, v), i) for i, v in enumerate(case_vecs)), reverse=True)
        print(f"[4] 模拟 RAG 检索 OK（向量化+相似度 {dt:.2f}s）:")
        for s, i in scores:
            print(f"    score={s:.4f}  case{i+1}: {cases[i][:50]}")
        print("    -> 检索命中 top1:", cases[scores[0][1]][:60])
    except Exception as e:
        print("[4] 模拟检索失败:", e)

def main():
    models = check_service()
    if models is None:
        sys.exit(1)
    test_embedding(models)
    test_chat(models)
    test_rag_sim()
    print("\n===== 最小链路验证结束 =====")

if __name__ == "__main__":
    main()
