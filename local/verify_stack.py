# -*- coding: utf-8 -*-
"""Verify stack runs on glibc 2.17 (CentOS 7)"""
import sys

print("=== Import test ===")
import fastapi, pandas, numpy, pydantic, qdrant_client
import ollama
print("imports OK: fastapi", fastapi.__version__,
      "| numpy", numpy.__version__,
      "| pandas", pandas.__version__,
      "| pydantic", pydantic.__version__)

print("=== Qdrant LOCAL mode test ===")
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
c = QdrantClient(path="/tmp/qdrt_test")
c.create_collection(collection_name="t", vectors_config=VectorParams(size=4, distance=Distance.COSINE))
c.upsert(collection_name="t", points=[PointStruct(id=1, vector=[0.1, 0.2, 0.3, 0.4], payload={"a": 1})])
r = c.query_points(collection_name="t", query=[0.1, 0.2, 0.3, 0.4], limit=1)
print("qdrant LOCAL hits:", len(r.points))
print("== ALL OK ==")
