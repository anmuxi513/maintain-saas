# -*- coding: utf-8 -*-
"""养护管理 SaaS - 应用配置"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# ---------- Ollama ----------
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen3.5:4b")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "bge-m3")
EMBED_DIM = 1024  # bge-m3 维度（与 EMBED_MODEL 绑定，切换模型需重建索引）

# ---------- 向量库 ----------
# 开发期用 LocalMode（内存），生产切服务器模式：
#   QDRANT_MODE=server, QDRANT_URL=http://127.0.0.1:6333
QDRANT_MODE = os.environ.get("QDRANT_MODE", "local")  # local | server
QDRANT_URL = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")
QDRANT_PATH = os.environ.get("QDRANT_PATH", str(BASE_DIR / "data" / "qdrant_local"))

# 集合命名
GENERAL_COLLECTION = "collection_general_maintain"

# ---------- 数据库 ----------
# 开发期 SQLite：sqlite:///data/maintain.db
# 生产期 PostgreSQL：postgresql://user:pass@host:5432/maintain
DB_URL = os.environ.get(
    "DB_URL",
    f"sqlite:///{BASE_DIR / 'data' / 'maintain.db'}",
)

# ---------- 检索参数 ----------
TOP_K_GENERAL = 3
TOP_K_TENANT = 3
SCORE_THRESHOLD = 0.5

# ---------- 生成参数 ----------
TEMPERATURE = 0.3
TOP_P = 0.9
NUM_CTX = 8192

# ---------- 提示词模板 ----------
PROMPT_FILE = BASE_DIR / "app" / "prompts" / "system_prompt.txt"

# ---------- 种子数据 ----------
SEED_DATA_FILE = BASE_DIR.parent / "通用知识库种子数据.md"
