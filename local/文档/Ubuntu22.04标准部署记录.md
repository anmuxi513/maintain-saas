# 养护管理 SaaS — Ubuntu 22.04 标准部署记录（与 CentOS 7 版并存）

> 目标：在 Ubuntu 22.04 上按**标准方式**再部署一套，与已有的 CentOS 7 容器版**完全隔离、互不影响**
> 部署日期：2026-09-02 · 已验证完整 RAG 问答可用

## 一、访问地址（两套并存对照）

| 服务 | Ubuntu 版 | CentOS 7 版 | 说明 |
|---|---|---|---|
| 前端 | `http://127.0.0.1:8090` | `http://127.0.0.1:8080` | 宿主端口隔离 |
| 后端 | 容器 8000（宿主 8001） | 容器 8000 | nginx /api 反代 |
| 元数据 | **PostgreSQL 14** | SQLite | Ubuntu 版生产化 |
| 向量库 | **Qdrant server 1.10.1** | Qdrant LocalMode | Ubuntu 版生产化 |
| 模型 | 宿主 Ollama qwen3.5:4b + bge-m3 | 同 | 共用宿主机 |

## 二、Ubuntu 版架构（标准生产化）

```
宿主 Windows
 ├─ Ollama (0.0.0.0:11434)                    共享推理
 └─ 容器 maintain-ubuntu (Ubuntu 22.04, glibc 2.35)
     ├─ Qdrant server 1.10.1   (6333)  向量库
     ├─ PostgreSQL 14          (5432)  元数据
     ├─ FastAPI (8000, Python 3.12 via micromamba /opt/py312)
     │     QDRANT_MODE=server、QDRANT_URL=http://127.0.0.1:6333
     │     DB_URL=postgresql://maintain:***@127.0.0.1:5432/maintain
     │     OLLAMA_HOST=http://host.docker.internal:11434
     └─ nginx (80→宿主8090) 托管 frontend_dist + /api 反代 8000
```

## 三、部署要点（Ubuntu 22.04 比 CentOS 7 顺滑处）

- **Python 3.12**：micromamba 装（Ubuntu 22.04 apt 只有 python3.10）
- **Qdrant server**：官方二进制 **v1.10.1** 可运行；最新版（v1.x latest）要求 glibc 2.38，Ubuntu 22.04 是 2.35，故用 1.10.1
- **PostgreSQL 14**：apt 安装，`pg_ctlcluster` 启动（容器无 systemd）
- **前端**：复用宿主 Windows 构建的 dist（Vite 8 需 Node 22，Ubuntu 容器免装 Node），nginx 托管

## 四、修过的项目代码（PG 模式兼容 bug）

`services/maintain-saas/app/db.py` —— 原 PG 分支调用 `conn.execute()`，但 psycopg2 connection 无此方法（需 cursor），且结果 tuple 无法 `dict(row)`。
修复：改用 `conn.cursor(cursor_factory=RealDictCursor)` + 显式 `cur.execute()`，保持与 sqlite3.Row 行为一致。**不影响 SQLite 模式功能。**

## 五、验证清单（全部通过）

- [x] `/health` ok
- [x] PostgreSQL 租户表：6 个租户（SQLite→PG 迁移）
- [x] Qdrant server 集合：collection_general_maintain(39条) + collection_tenant_1(4条) + collection_jtg5310_full
- [x] 前端 `http://127.0.0.1:8090` → 200
- [x] 完整 RAG 问答：`沥青路面龟裂120平米如何养护` → 返回方案+造价（64.5s，qwen3.5:4b，通用库3条命中）
- [x] 与 CentOS 7 版并存：`http://127.0.0.1:8080` 仍 200

## 六、重启恢复命令

```powershell
# 1. 宿主 Ollama（若未运行）
Start-Process "C:\Users\cc\Desktop\CC\养护管理模型\local\ollama\ollama.exe" -ArgumentList "serve" -WindowStyle Hidden

# 2. 启动 Ubuntu 容器
docker start maintain-ubuntu

# 3. 容器内启动 Qdrant server
docker exec -u root maintain-ubuntu bash -c "cd /opt/qdrant && nohup ./qdrant >/tmp/qdrant.log 2>&1 &"

# 4. 容器内启动 PostgreSQL
docker exec -u root maintain-ubuntu bash -c "pg_ctlcluster 14 main start"

# 5. 容器内启动后端（LLM_MODEL=qwen3:1.7b 为减压优化，关闭思考已内置）
docker exec -d -u root maintain-ubuntu bash -c "cd /opt/maintain/maintain-saas && env OLLAMA_HOST=http://host.docker.internal:11434 LLM_MODEL=qwen3:1.7b QDRANT_MODE=server QDRANT_URL=http://127.0.0.1:6333 DB_URL=postgresql://maintain:maintain123@127.0.0.1:5432/maintain /opt/py312/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >/tmp/backend.log 2>&1"

# 6. 容器内启动 nginx
docker exec -u root maintain-ubuntu bash -c "nginx 2>/dev/null || nginx"

# 7. 验证
curl http://127.0.0.1:8090/api/v1/auth/tenants
```

## 七、说明

1. Ubuntu 版走**生产化**中间件（Qdrant server + PostgreSQL），更接近企业标准；CentOS 7 版保留做对照/快速验证。
2. 两套共用宿主机 Ollama（0.0.0.0:11434），仅内网使用。
3. 远程服务器 `121.5.114.184` 全程未改动。
