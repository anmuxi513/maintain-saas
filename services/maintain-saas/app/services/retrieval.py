# -*- coding: utf-8 -*-
"""Qdrant 向量检索（通用库 + 租户库，LocalMode / 服务器模式统一接口）"""
import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, MatchAny, PointStruct, VectorParams

from app import config
from app.services import disease_map
from app.services import embed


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


def upsert_documents(client, collection_name: str, documents: list, payloads: list, batch_size: int = 20):
    """向量化并写入集合（分批向量化，避免 Ollama embed 单次输入过大返回 400）"""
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


def search(client, collection_name: str, query: str, top_k: int = 3, score_threshold: float = 0.5):
    """检索相似文档，返回 [{text, score, payload}]（score_threshold=None 表示不过滤）"""
    query_vector = embed.embed_texts(query)[0]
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
    """并行检索通用库 + 租户库"""
    general = search(client, config.GENERAL_COLLECTION, query, config.TOP_K_GENERAL, config.SCORE_THRESHOLD)
    tenant = search(client, tenant_collection, query, config.TOP_K_TENANT, config.SCORE_THRESHOLD)
    return general, tenant


def _full_hits(client, query: str) -> list:
    """规范全文兜底检索（按路面类型路由，多库合并）。集合不存在静默跳过。
    仅在调用方判定需要兜底时调用。"""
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
            hits = search(client, col, query, config.TOP_K_FULL, config.SCORE_THRESHOLD_FULL)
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
    general = search(client, config.GENERAL_COLLECTION, query, config.TOP_K_GENERAL, config.SCORE_THRESHOLD)
    tenant = search(client, tenant_collection, query, config.TOP_K_TENANT, config.SCORE_THRESHOLD)
    full = _full_hits(client, query) if _need_full_fallback(general, query) else []
    return general, tenant, full


def fast_search(client, tenant_collection: str, query: str):
    """速答专用三通道召回（租户：结构化过滤 + 向量放宽 + 旧数据文本兜底）。
    目的：录入数据"只要相关必被看到"，不因向量 top3/绝对阈值漏检。
    返回 (general, tenant_merged, full)，tenant_merged 与 triple_search 同构。
    """
    # ---------- 通道② 通用库（放宽）----------
    general = search(client, config.GENERAL_COLLECTION, query, 8, 0.35)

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

    # ② 向量检索（放宽 top20、低阈值 0.25）
    try:
        qv = embed.embed_texts(query)[0]
        hits = client.query_points(
            collection_name=tenant_collection, query=qv, limit=20,
            score_threshold=0.25, with_payload=True, with_vectors=False,
        ).points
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
    full = _full_hits(client, query) if _need_full_fallback(general, query) else []
    return general, tenant, full
