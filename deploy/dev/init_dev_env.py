# -*- coding: utf-8 -*-
"""开发环境初始化（团队共享，git 入库）

用途：向本地 dev PG(5433) + dev Qdrant(6335) 灌入标准数据
与生产（maintain-ubuntu）结构一致：6 租户 + 通用库39 + JTG5310全文33 + 演示案例

前置：
  1) dev 容器已启动：docker compose -f deploy/dev/docker-compose.dev.yml up -d
  2) 本机 Ollama 已运行且有 bge-m3 模型

运行：python deploy/dev/init_dev_env.py
"""
import os
import sys
from pathlib import Path
import warnings
warnings.filterwarnings("ignore")

# ---------- 自动定位工作区根（本文件在 <workspace>/deploy/dev/，上溯两级） ----------
WORKSPACE = Path(__file__).resolve().parent.parent.parent
SERVICE = WORKSPACE / "services" / "maintain-saas"
SCRIPTS = SERVICE / "scripts"
DATA = WORKSPACE / "data"
sys.path.insert(0, str(SERVICE))
sys.path.insert(0, str(SCRIPTS))

# ---------- 指向本地 dev 环境（端口与生产错开） ----------
os.environ["QDRANT_MODE"] = "server"
os.environ["QDRANT_URL"] = "http://127.0.0.1:6335"
os.environ["DB_URL"] = "postgresql://maintain:maintain123@127.0.0.1:5433/maintain"
os.environ["OLLAMA_HOST"] = "http://127.0.0.1:11434"

import psycopg2
from app import db, config
from app.services import retrieval

print(f"工作区: {WORKSPACE}")
print("=== [1/4] 初始化 dev PG 租户表 ===")
db.init_db()
print("  建表完成")

# 注册标准租户（与生产一致）
TENANTS = [
    ("市政集团第三分公司", "muni3"),
    ("道路养护工程有限公司", "yanghu4"),
    ("测试", "test"),
    ("演示租户A（有案例）", "1"),
    ("演示租户B（有案例）", "2"),
    ("养护管理公司", "yangguan"),
]
conn = psycopg2.connect(host="127.0.0.1", port=5433, user="maintain", password="maintain123", dbname="maintain")
cur = conn.cursor()
cur.execute("SELECT count(*) FROM tenants")
cnt = cur.fetchone()[0]
if cnt == 0:
    for name, code in TENANTS:
        try:
            db.create_tenant(name, code)
            print(f"  注册租户: {code} ({name})")
        except ValueError as e:
            print(f"  skip {code}: {e}")
else:
    print(f"  租户表已有 {cnt} 条，跳过注册")
conn.close()

print("\n=== [2/4] seed 通用知识库（JTG5310 精选版）===")
import seed_knowledge  # noqa: E402
seed_file = DATA / "通用知识库种子数据-JTG5310版.md"
if not seed_file.exists():
    print(f"  !! 种子文件不存在: {seed_file}")
    sys.exit(1)
seed_knowledge.seed_general(replace=True, seed_file=seed_file)
print("  通用库完成")

print("\n=== [3/4] seed JTG5310 全文库 ===")
import seed_jtg5310_full  # noqa: E402
jtg_txt = DATA / "JTG_T_5310-2026.txt"
if not jtg_txt.exists():
    print(f"  !! 规范文本不存在: {jtg_txt}")
    sys.exit(1)
# 覆盖模块级 SRC（其默认路径依赖容器结构，本地直接指定）
seed_jtg5310_full.SRC = seed_jtg5310_full.Path(jtg_txt)
seed_jtg5310_full.main()
print("  JTG5310 全文库完成")

print("\n=== [4/4] 演示租户案例（tenant_1 / tenant_2，先清空重建防重复）===")
client = retrieval.get_client()
for tid in (1, 2):
    col = f"collection_tenant_{tid}"
    try:
        client.delete_collection(col)
        print(f"  已清空 {col}")
    except Exception:
        pass
    seed_knowledge.seed_tenant(client, tenant_id=tid)
print("  案例完成")

print("\n=== 验证 ===")
for cname in sorted(x.name for x in client.get_collections().collections):
    print(f"  {cname}: {client.count(cname).count} 点")
print("\n完成。现在可启动本地后端连 dev 环境开发。")
