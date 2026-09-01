# -*- coding: utf-8 -*-
"""查看当前数据库数据总览：SQLite 租户表 + Qdrant 向量库各集合"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ---------- 1. SQLite（maintain.db：租户元数据） ----------
import sqlite3

DB = Path(r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\data\maintain.db")
print("=" * 60)
print("【1】SQLite 元数据库: maintain.db")
print("=" * 60)
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
print(f"表: {tables}\n")
for t in tables:
    rows = conn.execute(f"SELECT * FROM {t}").fetchall()
    cols = rows[0].keys() if rows else []
    print(f"表 [{t}]：{len(rows)} 行 | 列: {', '.join(cols)}")
    if rows:
        for r in rows:
            print("   " + " | ".join(f"{k}={r[k]}" for k in cols))
conn.close()

# ---------- 2. Qdrant 向量库 ----------
print()
print("=" * 60)
print("【2】Qdrant 向量库: data/qdrant_local/")
print("=" * 60)
from qdrant_client import QdrantClient
from app import config

client = QdrantClient(path=config.QDRANT_PATH)
collections = client.get_collections().collections
print(f"共 {len(collections)} 个集合\n")
for c in collections:
    info = client.get_collection(c.name)
    points, offset = [], None
    # 分页取全部点（LocalMode 支持 scroll）
    while True:
        batch, offset = client.scroll(collection_name=c.name, limit=50, offset=offset, with_payload=True, with_vectors=False)
        points.extend(batch)
        if offset is None:
            break
    print(f"集合 [{c.name}]：{len(points)} 条向量 | 维度 {info.config.params.vectors.size}")
    for i, p in enumerate(points):
        text = p.payload.get("text", "")[:55].replace("\n", " ")
        ref = p.payload.get("ref") or p.payload.get("project") or p.payload.get("category") or p.payload.get("source") or ""
        print(f"   {i + 1}. [{ref}] {text}")
    print()
