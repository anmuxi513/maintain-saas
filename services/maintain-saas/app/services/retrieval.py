# -*- coding: utf-8 -*-
"""Qdrant 向量检索（通用库 + 租户库，LocalMode / 服务器模式统一接口）"""
import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from app import config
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


def search(client, collection_name: str, query: str, top_k: int = 3, score_threshold: float = 0.5):
    """检索相似文档，返回 [{text, score, payload}]"""
    query_vector = embed.embed_texts(query)[0]
    results = client.query_points(
        collection_name=collection_name,
        query=query_vector,
        limit=top_k,
        score_threshold=score_threshold,
    ).points
    return [
        {"text": p.payload.get("text", ""), "score": p.score, "payload": p.payload}
        for p in results
    ]


def dual_search(client, tenant_collection: str, query: str):
    """并行检索通用库 + 租户库"""
    general = search(client, config.GENERAL_COLLECTION, query, config.TOP_K_GENERAL, config.SCORE_THRESHOLD)
    tenant = search(client, tenant_collection, query, config.TOP_K_TENANT, config.SCORE_THRESHOLD)
    return general, tenant


def triple_search(client, tenant_collection: str, query: str):
    """三库检索：精选通用库 + 租户库 + 规范全文库（兜底）
    兜底逻辑：精选库 top1 分数 < FULL_FALLBACK_THRESHOLD 才查规范全文。
    规范全文按路面类型路由：
      - 含"水泥/混凝土" → 水泥路面养护规范(JTJ073.1) 优先 + JTG5310 + CJJ36
      - 含"沥青"       → JTG5310 + CJJ36（沥青专用规范库上线后加入）
      - 其他           → JTG5310 + CJJ36
    各库取 top2 合并返回。
    """
    general = search(client, config.GENERAL_COLLECTION, query, config.TOP_K_GENERAL, config.SCORE_THRESHOLD)
    tenant = search(client, tenant_collection, query, config.TOP_K_TENANT, config.SCORE_THRESHOLD)
    full = []
    # 路面类型识别：水泥/混凝土 → 水泥规范库；沥青 → 沥青规范库
    is_cement = ("水泥" in query or "混凝土" in query or "砼" in query)
    is_asphalt = ("沥青" in query or "砼" not in query and "沥青" in query)
    # 触发兜底：精选库无命中/top1 低于阈值；或含明确路面类型时总查对应专用规范
    need_fallback = (not general or general[0]["score"] < config.FULL_FALLBACK_THRESHOLD) or is_cement or is_asphalt
    if need_fallback:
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
                pass  # 集合不存在时静默跳过（向后兼容旧部署）
    return general, tenant, full
