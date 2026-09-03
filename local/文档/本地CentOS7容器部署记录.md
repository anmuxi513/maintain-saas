# 养护管理 SaaS — 本地 CentOS 7 容器部署记录

> 目标：把服务部署到**本地 CentOS 7 测试容器**中，用于本地验证部署效果（不改动远程服务器）
> 部署日期：2026-09-02 · 已验证完整 RAG 问答可用

## 一、最终访问地址

| 服务 | 地址 | 说明 |
|---|---|---|
| 前端页面 | `http://127.0.0.1:8080` | nginx 托管（容器 80 → 宿主 8080） |
| 后端 API | 前端 `/api/*`（nginx 反代） | FastAPI 跑在容器内 8000 |
| Swagger 文档 | `http://127.0.0.1:8080/api/...`（经反代） | — |
| Ollama | `http://127.0.0.1:11434` | 宿主机 Windows 运行（宿主，非容器） |

## 二、架构（CentOS 7 兼容适配版）

```
宿主 Windows
 ├─ Ollama (local\ollama\ollama.exe, serve, 0.0.0.0:11434)  ← 推理服务
 └─ Docker 容器 centos7-dev (CentOS 7, glibc 2.17)
     ├─ nginx (80)  → 托管前端 dist  + /api 反代 8000
     ├─ FastAPI (8000, Python 3.12 via micromamba /opt/py312)
     │    OLLAMA_HOST=http://host.docker.internal:11434
     │    QDRANT_MODE=local (data/qdrant_local)
     └─ /opt/maintain/
         ├─ maintain-saas/  后端代码 + data/ (SQLite + 向量库)
         └─ frontend/dist/  前端构建产物
```

## 三、关键技术突破（CentOS 7 glibc 2.17）

CentOS 7 的 glibc 2.17 无法运行最新 Miniconda / Node 22 / Ollama（均要求 glibc 2.28+）。
通过以下**兼容适配**在不改业务源码的前提下全部跑通：

| 组件 | 适配方案 |
|---|---|
| Python 3.12 | **micromamba**（glibc 2.17 可跑）装 python=3.12 + conda-forge 依赖 |
| numpy/pandas/fastapi 等 | conda-forge 提供 manylinux_2_17 兼容轮子（pip 会触发源码编译而失败） |
| qdrant-client | 用 **1.19.0**（与本地 Windows 一致），1.18 读不了迁移数据 |
| 前端 Vite 8 | **免 Node**——直接用已构建 `dist/` + nginx 托管 |
| Ollama | 改在**宿主机 Windows** 运行，容器经 `host.docker.internal:11434` 连接 |

## 四、验证清单（全部通过）

- [x] `/health` → `{"status":"ok"}`
- [x] `/api/v1/auth/tenants` → 6 个租户（SQLite 迁移成功）
- [x] `/api/v1/knowledge/collections` → 6 个向量集合
- [x] 完整 RAG 问答：`沥青路面龟裂120平米如何养护` → 返回方案+造价+免责声明（58s，qwen3.5:4b，通用库3条+租户库3条）

## 五、重启恢复命令

```powershell
# 1. 确保 Ollama 在宿主运行（若未运行）
Start-Process "C:\Users\cc\Desktop\CC\养护管理模型\local\ollama\ollama.exe" -ArgumentList "serve" -WindowStyle Hidden
#   （OLLAMA_HOST 需 0.0.0.0:11434；模型已在本机，无需重拉）

# 2. 确保容器在运行
docker start centos7-dev

# 3. 容器内启动后端（若未运行）
docker exec -u root centos7-dev bash -c "pkill -f 'uvicorn app.main' 2>/dev/null; sleep 2; cd /opt/maintain/maintain-saas && nohup env OLLAMA_HOST=http://host.docker.internal:11434 /opt/py312/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/backend.log 2>&1 &"

# 4. 容器内启动 nginx（若未运行）
docker exec -u root centos7-dev bash -c "nginx 2>/dev/null || nginx"

# 5. 验证
curl http://127.0.0.1:8080/api/v1/auth/tenants
```

## 六、注意事项

1. **Ollama 在宿主机**内网暴露 11434（`0.0.0.0`），仅限本机/内网开发使用；生产勿暴露公网。
2. 容器内存 6.7GB，宿主总 13.9GB，跑 qwen3.5:4b CPU 推理单次约 50-60s（正常）。
3. 若需**长期稳定**建议按《服务器部署指南》用 Ubuntu 22.04 底座 + Qdrant server + PostgreSQL。
4. 远程服务器 `121.5.114.184` 全程未改动。
