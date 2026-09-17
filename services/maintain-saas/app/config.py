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
# JTG5310 规范全文库（兜底检索用）
JTG5310_FULL_COLLECTION = "collection_jtg5310_full"
# CJJ36 城镇道路养护规范全文库（兜底检索用，2025 新增）
CJJ36_FULL_COLLECTION = "collection_cjj36_full"
# 水泥混凝土路面养护规范 JTJ073.1-2001 全文库（水泥路面问题检索）
CEMENT_SPEC_COLLECTION = "collection_cement_pavement_full"
# 沥青路面养护规范 JTG5142-2019 全文库（沥青路面问题检索）
ASPHALT_SPEC_COLLECTION = "collection_asphalt_spec_full"

# ---------- 数据库 ----------
# 开发期 SQLite：sqlite:///data/maintain.db
# 生产期 PostgreSQL：postgresql://user:pass@host:5432/maintain
DB_URL = os.environ.get(
    "DB_URL",
    f"sqlite:///{BASE_DIR / 'data' / 'maintain.db'}",
)

# ---------- 向量化容错（CPU 推理 / 长文本块场景可调）----------
# 服务器实测：CPU 单机 + 长规范条款时，20 条/批可能超过 2 分钟；故超时可配、批大小可调
EMBED_TIMEOUT = int(os.environ.get("EMBED_TIMEOUT", "600"))        # 单次 embed 请求超时（秒）
EMBED_RETRIES = int(os.environ.get("EMBED_RETRIES", "2"))          # 超时/失败后的重试次数
EMBED_BATCH_SIZE = int(os.environ.get("EMBED_BATCH_SIZE", "8"))    # 每批文本数（CPU 建议 8）
EMBED_MAX_CHARS = int(os.environ.get("EMBED_MAX_CHARS", "2000"))   # 单条文本最大字符数（超出截断）
EMBED_MAX_BATCH = int(os.environ.get("EMBED_MAX_BATCH", "8"))      # 单次请求最大条数（硬上限）

# ---------- 检索参数 ----------
TOP_K_GENERAL = 3
TOP_K_TENANT = 3
SCORE_THRESHOLD = 0.5
# JTG5310 全文库兜底参数
TOP_K_FULL = 2                     # 全文库只取 top2，压低噪音
SCORE_THRESHOLD_FULL = 0.55        # 全文库阈值略高
FULL_FALLBACK_THRESHOLD = 0.6      # 精选库 top1 低于此分才查全文库（兜底触发条件）

# ---------- 生成参数 ----------
TEMPERATURE = 0.3
TOP_P = 0.9
NUM_CTX = 8192

# ---------- 提示词模板 ----------
PROMPT_FILE = BASE_DIR / "app" / "prompts" / "system_prompt.txt"

# ---------- 编码专家（代码编辑模型，增量功能，默认关闭） ----------
# 走 DeepSeek 官方 OpenAI 兼容 API；未配置 CODER_API_KEY 时编码专家模式不可用
CODER_ENABLED = os.environ.get("CODER_ENABLED", "0") == "1"
CODER_API_BASE = os.environ.get("CODER_API_BASE", "https://api.deepseek.com")
CODER_API_KEY = os.environ.get("CODER_API_KEY", "")
CODER_MODEL = os.environ.get("CODER_MODEL", "deepseek-v4-flash")
CODER_MAX_TOKENS = int(os.environ.get("CODER_MAX_TOKENS", "8000"))

# ---------- 细目清单（价格数据源）----------
# auto（默认）：公共清单读 PG（可维护），PG 无数据时回退 data/price_list.json
# json：强制公共清单读文件（与改造前完全一致，出问题时可一键回退）
PRICE_SOURCE = os.environ.get("PRICE_SOURCE", "auto")
# 运行期清单缓存 TTL（秒）：写操作会主动失效，无需重启
PRICE_CACHE_TTL = float(os.environ.get("PRICE_CACHE_TTL", "300"))
# 租户清单未命中时是否允许回退公共清单取价（False=命中不到就按"待现场踏勘"处理）
PRICE_FALLBACK_PUBLIC = os.environ.get("PRICE_FALLBACK_PUBLIC", "1") == "1"

# ---------- 外部 BVR 业务库（巡查系统，只读接入）----------
# 连接串只从环境变量读取，不写入代码/配置；未配置时相关功能自动降级为"未接入"
# 例：BVR_DB_URL=postgresql://用户名:密码@host:5432/bvr
BVR_DB_URL = os.environ.get("BVR_DB_URL", "")
BVR_CONNECT_TIMEOUT = int(os.environ.get("BVR_CONNECT_TIMEOUT", "10"))
# 写连接（默认回退到 BVR_DB_URL）；只允许写 bvr_ai schema
BVR_WRITE_DB_URL = os.environ.get("BVR_WRITE_DB_URL", "")
# 初始化 SQL（建 bvr_ai schema 与 3 张表）
BVR_INIT_SQL = os.environ.get(
    "BVR_INIT_SQL", str(BASE_DIR.parent.parent / "deploy" / "bvr" / "001_init_price_schema.sql"))

# ---------- 种子数据 ----------
SEED_DATA_FILE = BASE_DIR.parent / "通用知识库种子数据.md"
