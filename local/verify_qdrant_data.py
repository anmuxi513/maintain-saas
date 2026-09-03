# -*- coding: utf-8 -*-
"""Test reading migrated qdrant_local data with qdrant-client 1.19"""
from qdrant_client import QdrantClient

path = "/opt/maintain/maintain-saas/data/qdrant_local"
try:
    c = QdrantClient(path=path)
    cols = c.get_collections().collections
    print("OK collections:", [x.name for x in cols])
    for col in cols:
        info = c.get_collection(col.name)
        print("  ", col.name, "points=", info.points_count, "dim=", info.vectors)
except Exception as e:
    print("FAIL:", type(e).__name__, str(e)[:400])
