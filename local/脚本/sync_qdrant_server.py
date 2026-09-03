# -*- coding: utf-8 -*-
"""同步脚本：本地 Qdrant server(1.19) → 容器 Qdrant server(1.10.1)
1) 从本地 server 读取全部集合的全部点（向量+payload）
2) 在目标 server 创建相同集合（1024维 COSINE，与源参数一致）
3) upsert 所有点（按集合）
运行: python sync_qdrant_server.py --src http://127.0.0.1:6334 --dst http://127.0.0.1:6333
"""
import argparse
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="http://127.0.0.1:6334", help="源 Qdrant URL")
    ap.add_argument("--dst", default="http://127.0.0.1:6333", help="目标 Qdrant URL")
    args = ap.parse_args()

    src = QdrantClient(url=args.src)
    dst = QdrantClient(url=args.dst)

    src_cols = {c.name for c in src.get_collections().collections}
    dst_cols = {c.name for c in dst.get_collections().collections}
    print(f"[1] 源集合({len(src_cols)}): {sorted(src_cols)}")
    print(f"    目标已有({len(dst_cols)}): {sorted(dst_cols)}")

    for cname in sorted(src_cols):
        if cname in dst_cols:
            print(f"[skip] {cname} 已存在于目标")
            continue
        # 复制集合配置
        info = src.get_collection(cname)
        dst.create_collection(
            collection_name=cname,
            vectors_config=VectorParams(size=1024, distance=Distance.COSINE),
        )
        print(f"[create] {cname} 已创建")

    # 逐集合复制点（只复制目标缺少的集合，避免覆盖已有数据）
    for cname in sorted(src_cols):
        if cname in dst_cols:
            continue
        print(f"[copy] {cname} 开始复制...")
        offset = None
        n = 0
        while True:
            batch, offset = src.scroll(
                collection_name=cname, limit=100, offset=offset,
                with_payload=True, with_vectors=True,
            )
            if not batch:
                break
            dst.upsert(
                collection_name=cname,
                points=[
                    PointStruct(
                        id=p.id,
                        vector=p.vector,
                        payload=p.payload or {},
                    )
                    for p in batch
                ],
            )
            n += len(batch)
            if offset is None:
                break
        print(f"    {cname}: 复制 {n} 点")
    print("[done]")


if __name__ == "__main__":
    main()
