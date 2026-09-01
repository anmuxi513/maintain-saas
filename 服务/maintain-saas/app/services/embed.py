# -*- coding: utf-8 -*-
"""bge-m3 embedding 封装（通过 Ollama API）"""
import json
import urllib.request

from app import config


def embed_texts(texts):
    """批量向量化文本，返回向量列表"""
    if isinstance(texts, str):
        texts = [texts]
    payload = {"model": config.EMBED_MODEL, "input": texts}
    req = urllib.request.Request(
        config.OLLAMA_HOST + "/api/embed",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["embeddings"]
