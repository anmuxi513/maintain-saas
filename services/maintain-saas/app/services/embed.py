# -*- coding: utf-8 -*-
"""bge-m3 embedding 封装（通过 Ollama API）

服务器实测踩过的两个坑（均已在此处兜住）：
  1) 单次请求过长/文本块过大 → Ollama 单并发槽位被堵住，一次 embed 拖到 34~155 秒，
     连带后续问答请求排队（表现为"问答要几分钟"）。
     → 对策：单条文本按 EMBED_MAX_CHARS 截断（默认 2000 字），并限制单批条数。
  2) 默认 120s 超时太紧 → 客户端断开，Ollama 侧留下 400 + 2m0s 的取消记录。
     → 对策：超时可配（EMBED_TIMEOUT，默认 600s）+ 失败重试（EMBED_RETRIES，默认 2）。
"""
import json
import time
import urllib.request

from app import config


def _clip(text: str, limit: int) -> str:
    """按字符数截断（保留头部：规范条款/台账描述的关键信息都在前部）"""
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit]


def embed_texts(texts, timeout: int | None = None, retries: int | None = None):
    """批量向量化文本，返回向量列表（带截断保护、超时与重试）"""
    if isinstance(texts, str):
        texts = [texts]

    max_chars = int(getattr(config, "EMBED_MAX_CHARS", 2000))
    max_batch = int(getattr(config, "EMBED_MAX_BATCH", 8))
    if len(texts) > max_batch:                      # 兜底：防止外部一次塞太多
        texts = texts[:max_batch]
    payload_texts = [_clip(str(t or ""), max_chars) for t in texts]

    timeout = int(timeout or getattr(config, "EMBED_TIMEOUT", 600))
    retries = int(getattr(config, "EMBED_RETRIES", 2)) if retries is None else int(retries)

    body = json.dumps({"model": config.EMBED_MODEL, "input": payload_texts}).encode("utf-8")
    last_exc = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            config.OLLAMA_HOST + "/api/embed",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data["embeddings"]
        except Exception as exc:                     # noqa: BLE001 —— 超时/连接错误统一重试
            last_exc = exc
            if attempt < retries:
                wait = 2 * (attempt + 1)
                print(f"    [embed] 第 {attempt + 1} 次失败（{type(exc).__name__}），{wait}s 后重试"
                      f"（批 {len(payload_texts)} 条 / 单条≤{max_chars} 字，超时 {timeout}s）",
                      flush=True)
                time.sleep(wait)
    raise last_exc
