# -*- coding: utf-8 -*-
"""迁移脚本：Qdrant LocalMode → 服务器模式
1) 从 LocalMode (data/qdrant_local) 读取全部集合的全部点（向量+payload）
2) 在服务器 (localhost:6333) 创建相同集合（1024维 COSINE）
3) upsert 所有点
运行: python scripts/migrate_qdrant.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct

from app import config

LOCAL_PATH = config.QDRANT_PATH        # data/qdrant_local
SERVER_URL = config.QDRANT_URL         # http://127.0.0.1:6333
DIM = config.EMBED_DIM                 # 1024


def main():
    print(f"[1] 读取 LocalMode: {LOCAL_PATH}")
    local = QdrantClient(path=LOCAL_PATH)
    collections = [c.name for c in local.get_collections().collections]
    print(f"    发现 {len(collections)} 个集合")

    print(f"[2] 连接服务器: {SERVER_URL}")
    server = QdrantClient(url=SERVER_URL)

    total_points = 0
    for cname in collections:
        # 读取全部点（含向量与 payload）
        points, offset, batch = [], None, None
        while True:
            batch, offset = local.scroll(
                collection_name=cname, limit=100, offset=offset,
                with_payload=True, with_vectors=True,
            )
            points.extend(batch)
            if offset is None:
                break

        # 服务器端建集合（若不存在）
        existing = [c.name for c in server.get_collections().collections]
        if cname not in existing:
            server.create_collection(
                collection_name=cname,
                vectors_config=VectorParams(size=DIM, distance=Distance.COSINE),
            )

        # 批量 upsert（保留原 id / 向量 / payload）
        structs = [
            PointStruct(id=p.id, vector=p.vector, payload=p.payload)
            for p in points
        ]
        if structs:
            for i in range(0, len(structs), 64):
                server.upsert(collection_name=cname, points=structs[i:i + 64])

        total_points += len(structs)
        print(f"    [{cname}] 迁移 {len(structs)} 条")

    local.close()
    print(f"[3] 完成！共迁移 {total_points} 条向量到服务器模式")
    print(f"    Web UI: http://127.0.0.1:6333/dashboard")


if __name__ == "__main__":
    main()
