# -*- coding: utf-8 -*-
"""Qdrant 向量检索（通用库 + 租户库，LocalMode / 服务器模式统一接口）

★ 向量通道降级（2026-09-15）：embedding（bge-m3）跑在宿主 Ollama 上，是问答链路的硬依赖。
   一旦 Ollama 不可用，原来 `search()` 会直接抛异常 → 全量模式整条问答不可用。
   现在改为**自动降级**：embedding 取不到向量时，改用「结构化字段过滤 + 文本匹配」通道继续召回，
   不再抛错；上层可通过 `vector_ready()` / `vector_note()` 得知当前是否处于降级状态并提示用户。
"""
import logging
import re
import time
import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, MatchAny, PointStruct, VectorParams

from app import config
from app.services import disease_map
from app.services import embed

log = logging.getLogger("app.retrieval")

VECTOR_DOWN_NOTE = "向量检索通道不可用（本地 Ollama embedding 未就绪），本次已改用结构化字段 + 文本匹配召回，结果可能不全"

# 最近一次 embedding 调用状态（进程级；供上层标注降级提示）
_VECTOR_STATE = {"ok": True, "ts": 0.0, "err": ""}


def vector_ready() -> bool:
    """最近一次 embedding 是否成功（True=向量通道正常）"""
    return bool(_VECTOR_STATE.get("ok"))


def vector_status() -> dict:
    return dict(_VECTOR_STATE)


def vector_note() -> str:
    """降级提示文案；向量通道正常时返回空串"""
    return "" if vector_ready() else VECTOR_DOWN_NOTE


def _embed_query(query: str) -> list | None:
    """取查询向量；Ollama/embedding 不可用时返回 None（调用方走非向量通道），不抛异常"""
    try:
        vec = embed.embed_texts(query)[0]
        _VECTOR_STATE.update({"ok": True, "ts": time.time(), "err": ""})
        return vec
    except Exception as e:  # noqa: BLE001 —— embedding 不可用不允许打断问答
        _VECTOR_STATE.update({"ok": False, "ts": time.time(),
                              "err": f"{type(e).__name__}: {e}"[:200]})
        log.warning("[retrieval] embedding 不可用（%s）→ 降级为结构化/文本通道", e)
        return None


# ---------------- 无向量兜底：文本匹配扫描 ----------------

_TEXT_SCAN_LIMIT = 2000      # 单集合最多扫描条数（滚动读取，避免全量扫大集合）
_TEXT_CJK = re.compile(r"[\u4e00-\u9fff]{2,}")


def _text_terms(query: str) -> set:
    """从查询里抽匹配词：病种名/别名/代码 + 连续中文片段（≥2 字）"""
    terms = set()
    try:
        for d in disease_map.resolve_query(query):
            for k in ("code", "name", "word"):
                v = (d.get(k) or "").strip()
                if v:
                    terms.add(v)
    except Exception:
        pass
    for m in _TEXT_CJK.findall(query or ""):
        if 2 <= len(m) <= 8:
            terms.add(m)
    # 中文整句也留一个"包含式"匹配机会（长句原样出现时命中）
    q = (query or "").strip()
    if 4 <= len(q) <= 40:
        terms.add(q)
    return terms


def _text_scan(client, collection_name: str, query: str, top_k: int, score_threshold: float | None):
    """无向量通道时的兜底召回：滚动读取（≤2000 条）后按词面重合度打分。
    打分刻意落在 0.5~0.95：既能过常规阈值，又不会伪装成高置信语义命中。
    """
    terms = _text_terms(query)
    if not terms:
        return []
    try:
        points, _ = client.scroll(collection_name=collection_name, limit=_TEXT_SCAN_LIMIT,
                                  with_payload=True, with_vectors=False)
    except Exception as e:  # noqa: BLE001
        log.warning("[retrieval] 文本兜底扫描失败 %s: %s", collection_name, e)
        return []
    scored = []
    for p in points:
        pl = p.payload or {}
        text = str(pl.get("text", ""))
        if not text:
            continue
        hit = sum(1 for t in terms if t and t in text)
        if hit <= 0:
            continue
        score = min(0.95, 0.5 + 0.08 * hit)
        if score_threshold is not None and score < score_threshold:
            continue
        scored.append({"text": text, "score": float(score),
                       "payload": pl, "channel": "text_fallback"})
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


def get_client():
    """获取 Qdrant 客户端（开发 LocalMode / 生产服务器）"""
    if config.QDRANT_MODE == "server":
        return QdrantClient(url=config.QDRANT_URL)
    return QdrantClient(path=config.QDRANT_PATH)


def ensure_collection(client, collection_name: str):
    """确保集合存在（向量维度固定）"""
    collections = [c.name for c in client.get_collections().collections]
    if collection_name not in collections:
        client.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(size=config.EMBED_DIM, distance=Distance.COSINE),
        )
        print(f"[retrieval] 已创建集合: {collection_name}")


def upsert_documents(client, collection_name: str, documents: list, payloads: list,
                     batch_size: int | None = None):
    """向量化并写入集合（分批向量化，避免 Ollama embed 单次输入过大返回 400）

    batch_size 默认取 config.EMBED_BATCH_SIZE（CPU 环境建议 8；可用环境变量调）
    """
    if batch_size is None:
        batch_size = int(getattr(config, "EMBED_BATCH_SIZE", 8))
    ensure_collection(client, collection_name)
    total = 0
    for start in range(0, len(documents), batch_size):
        batch_docs = documents[start:start + batch_size]
        batch_payloads = payloads[start:start + batch_size]
        vectors = embed.embed_texts(batch_docs)
        points = []
        for i, (doc, vec, pl) in enumerate(zip(batch_docs, vectors, batch_payloads)):
            point_id = pl.get("point_id") or str(uuid.uuid4())
            points.append(PointStruct(
                id=point_id,
                vector=vec,
                payload={**pl, "text": doc},
            ))
        client.upsert(collection_name=collection_name, points=points)
        total += len(points)
        print(f"    [upsert] {min(start + batch_size, len(documents))}/{len(documents)}", flush=True)
    return total


def _query_points_retry(client, retries: int = 2, **kwargs):
    """Qdrant 查询带重试：并发/负载高时偶发读超时，重试可避免问答直接 500（长期稳定性）"""
    import time as _t
    last = None
    for i in range(retries + 1):
        try:
            return client.query_points(**kwargs).points
        except Exception as e:      # qdrant_client 的 ResponseHandlingException / 网络超时
            last = e
            if i < retries:
                _t.sleep(0.4 * (i + 1))
    raise last


def search(client, collection_name: str, query: str, top_k: int = 3, score_threshold: float = 0.5,
           query_vector: list | None = None):
    """检索相似文档，返回 [{text, score, payload}]（score_threshold=None 表示不过滤）

    query_vector 可传入"已算好的查询向量"以复用——一次问答会查多个集合，
    必须只算一次向量（服务器实测：每次 embed 3s+，重复 5~6 次会让检索阶段超过 20s）。
    ★ embedding 不可用时自动降级为文本匹配扫描（不抛异常，保证问答链路不中断）"""
    if query_vector is None:
        query_vector = _embed_query(query)
    if query_vector is None:
        return _text_scan(client, collection_name, query, top_k, score_threshold)
    kwargs = dict(collection_name=collection_name, query=query_vector, limit=top_k,
                  with_payload=True, with_vectors=False)
    if score_threshold is not None:
        kwargs["score_threshold"] = score_threshold
    results = _query_points_retry(client, **kwargs)
    return [
        {"text": p.payload.get("text", ""), "score": p.score, "payload": p.payload}
        for p in results
    ]


def dual_search(client, tenant_collection: str, query: str):
    """并行检索通用库 + 租户库（查询向量复用一次）"""
    qv = _embed_query(query)
    general = search(client, config.GENERAL_COLLECTION, query, config.TOP_K_GENERAL,
                     config.SCORE_THRESHOLD, query_vector=qv)
    tenant = search(client, tenant_collection, query, config.TOP_K_TENANT,
                    config.SCORE_THRESHOLD, query_vector=qv)
    return general, tenant


def _full_hits(client, query: str, query_vector: list | None = None) -> list:
    """规范全文兜底检索（按路面类型路由，多库合并）。集合不存在静默跳过。
    仅在调用方判定需要兜底时调用。query_vector 复用调用方已算好的向量，避免重复 embed。"""
    full = []
    is_cement = ("水泥" in query or "混凝土" in query or "砼" in query)
    is_asphalt = ("沥青" in query)
    spec_order = [config.JTG5310_FULL_COLLECTION, config.CJJ36_FULL_COLLECTION]
    if is_cement:
        spec_order.insert(0, config.CEMENT_SPEC_COLLECTION)
    if is_asphalt:
        spec_order.insert(0, config.ASPHALT_SPEC_COLLECTION)
    for col in spec_order:
        try:
            hits = search(client, col, query, config.TOP_K_FULL, config.SCORE_THRESHOLD_FULL,
                          query_vector=query_vector)
            full = full + hits
        except Exception:
            pass
    return full


def _need_full_fallback(general: list, query: str) -> bool:
    """是否需要规范全文兜底：精选库无命中/top1 低于阈值；或含明确路面类型"""
    is_cement = ("水泥" in query or "混凝土" in query or "砼" in query)
    is_asphalt = ("沥青" in query)
    return (not general or general[0]["score"] < config.FULL_FALLBACK_THRESHOLD) or is_cement or is_asphalt


def triple_search(client, tenant_collection: str, query: str):
    """三库检索：精选通用库 + 租户库 + 规范全文库（兜底）
    兜底逻辑：精选库 top1 分数 < FULL_FALLBACK_THRESHOLD 才查规范全文。
    规范全文按路面类型路由：
      - 含"水泥/混凝土" → 水泥路面养护规范(JTJ073.1) 优先 + JTG5310 + CJJ36
      - 含"沥青"       → 沥青专用规范 + JTG5310 + CJJ36
      - 其他           → JTG5310 + CJJ36
    """
    qv = _embed_query(query)                     # ★ 只算一次，后续所有集合复用
    general = search(client, config.GENERAL_COLLECTION, query, config.TOP_K_GENERAL, config.SCORE_THRESHOLD,
                     query_vector=qv)
    if not vector_ready():
        # ★ embedding 不可用：用「结构化字段 + 文本兜底」通道替代向量通道（速答同源），
        #   保证全量模式在宿主 Ollama 掉线时依然能给出结果，而不是整条问答失败。
        _, tenant, full = fast_search(client, tenant_collection, query)
        return general, tenant, full
    tenant = search(client, tenant_collection, query, config.TOP_K_TENANT, config.SCORE_THRESHOLD,
                    query_vector=qv)
    full = _full_hits(client, query, query_vector=qv) if _need_full_fallback(general, query) else []
    return general, tenant, full


def fast_search(client, tenant_collection: str, query: str):
    """速答专用三通道召回（租户：结构化过滤 + 向量放宽 + 旧数据文本兜底）。
    目的：录入数据"只要相关必被看到"，不因向量 top3/绝对阈值漏检。
    返回 (general, tenant_merged, full)，tenant_merged 与 triple_search 同构。
    """
    # ---------- 通道② 通用库（放宽）----------
    qv = _embed_query(query)                    # ★ 查询向量只算一次，全通道复用（实测可省 15~20s）
    general = search(client, config.GENERAL_COLLECTION, query, 8, 0.35, query_vector=qv)

    # ---------- 租户三通道 ----------
    qdis = disease_map.resolve_query(query)
    codes = {d["code"] for d in qdis}
    qnames = {d["name"] for d in qdis}
    qwords = {d["word"] for d in qdis}
    tenant = []
    seen = set()

    def _add(p, score):
        pl = p.payload or {}
        key = str(pl.get("ref") or p.id)
        if key in seen:
            return
        seen.add(key)
        tenant.append({"text": pl.get("text", ""), "score": float(score), "payload": pl})

    # ① 结构化字段过滤：disease_code 精确命中，取全量（新导入台账）
    structured_hit = False
    if codes:
        try:
            res = client.scroll(
                collection_name=tenant_collection, limit=2000,
                scroll_filter=Filter(must=[FieldCondition(key="disease_code",
                                                          match=MatchAny(any=sorted(codes)))]),
                with_payload=True, with_vectors=False,
            )
            for p in res[0]:
                _add(p, 0.99)
            structured_hit = bool(res[0])
        except Exception:
            pass

    # ② 向量检索（放宽 top20、低阈值 0.25）；embedding 不可用时跳过，由 ①③ 通道兜底
    qv = _embed_query(query) if qv is None else qv
    if qv is not None:
        try:
            hits = _query_points_retry(client, collection_name=tenant_collection, query=qv, limit=20,
                                       score_threshold=0.25, with_payload=True, with_vectors=False)
            for p in hits:
                _add(p, p.score)
        except Exception:
            pass

    # ③ 旧数据文本兜底：无结构化字段的点，按病种/别名命中补全（集合过大时跳过）
    if qnames or qwords:
        try:
            info = client.get_collection(tenant_collection)
            if info.points_count <= 5000:
                res = client.scroll(collection_name=tenant_collection, limit=2000,
                                    with_payload=True, with_vectors=False)
                for p in res[0]:
                    pl = p.payload or {}
                    if pl.get("disease_code"):
                        continue  # 新数据由①覆盖
                    text = str(pl.get("text", ""))
                    if any(n in text for n in qnames) or any(w in text for w in qwords):
                        _add(p, 0.6)
        except Exception:
            pass

    # 结构化/强命中优先排序（select_case 再做同病+等级择优）
    tenant.sort(key=lambda h: h["score"], reverse=True)

    # ---------- 规范全文兜底（按需；fast 场景：规范问题需依据提示/L3 上下文）----------
    full = _full_hits(client, query, query_vector=qv) if _need_full_fallback(general, query) else []
    return general, tenant, full
