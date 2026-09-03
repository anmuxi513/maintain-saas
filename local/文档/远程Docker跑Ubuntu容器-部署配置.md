# 远程 Docker 跑 Ubuntu 容器 — 部署配置清单

> 方案：**不重装远程系统**，在远程 CentOS 7 服务器的 Docker 里跑一个 Ubuntu 22.04 容器，把"养护管理 SaaS"完整部署进去。
> 远程现状：CentOS 7 / Docker 20.10.17（运行中）/ 16 线程 / 64GB 内存 / 296GB 盘（已用 232GB，剩 53GB）。
> 不动远程系统盘与原有内容，只新增容器。

---

## 一、远程服务器资源需求核对

| 资源 | 建议 | 远程现状 | 结论 |
|---|---|---|---|
| Docker | 已装、可 `docker`、可 `sudo` | 20.10.17 运行中 | ✅（需确认 docker 命令免密/有权限） |
| 内存 | ≥16GB | 64GB | ✅ 很宽裕 |
| CPU | 8 核+ | 16 线程 | ✅ |
| GPU | 无（纯 CPU） | 无 | ✅ 按 CPU 配置，单答 50-90s |
| 磁盘可用 | ≥15GB | 剩 53GB | ⚠️ 够；若跑 qwen3.5:9b 或导入大台账需再评估 |
| 网络出口 | 可拉 docker 镜像 + GitHub | 待确认 | ⚠️ 国内建议镜像加速（aliyun/tuna/ghproxy） |

---

## 二、Docker Compose 部署配置（核心）

前置：上传 `services/maintain-saas/`（含已修复 db.py）、`frontend/dist/`、`deploy/nginx.conf` 到远程 `/opt/maintain/`。

```yaml
# /opt/maintain/docker-compose.yml
services:
  ollama:
    image: ollama/ollama:latest
    ports: ["11434:11434"]                 # 仅内网（外网勿暴露）
    volumes: [ollama_models:/root/.ollama]
  qdrant:
    image: qdrant/qdrant:v1.10.1           # ★Ubuntu 22.04 下必须 v1.10.1（新版要 glibc 2.38）
    ports: ["6333:6333"]                   # 仅内网
    volumes: [qdrant_data:/qdrant/storage]
  postgres:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: maintain
      POSTGRES_PASSWORD: __CHANGE_ME__
      POSTGRES_DB: maintain
    ports: ["5432:5432"]                   # 供 DBeaver/管理
    volumes: [pgdata:/var/lib/postgresql/data]
  backend:
    build: ./maintain-saas                 # 用已修复 db.py
    environment:
      - OLLAMA_HOST=http://ollama:11434
      - QDRANT_MODE=server
      - QDRANT_URL=http://qdrant:6333
      - DB_URL=postgresql://maintain:__CHANGE_ME__@postgres:5432/maintain
    depends_on: [ollama, qdrant, postgres]
    ports: ["8000:8000"]
  frontend:
    image: nginx:alpine
    volumes:
      - ./frontend/dist:/usr/share/nginx/html:ro
      - ./deploy/nginx.conf:/etc/nginx/conf.d/default.conf:ro
    ports: ["80:80"]                       # 对外前端
    depends_on: [backend]
volumes:
  ollama_models: {}
  qdrant_data: {}
  pgdata: {}
```

### backend 的 Dockerfile（已修复 db.py）
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY maintain-saas/ /app/
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
    fastapi uvicorn qdrant-client==1.10.1 ollama pandas openpyxl numpy psycopg2-binary
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
```

### nginx.conf（前端 + /api 反代 + SSE）
```nginx
server {
    listen 80;
    server_name _;
    root /usr/share/nginx/html;
    index index.html;
    location / { try_files $uri $uri/ /index.html; }
    location /api/ {
        proxy_pass http://backend:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_buffering off;      # SSE 必需
        proxy_cache off;
        proxy_read_timeout 600s;
    }
}
```

---

## 三、初始化与启动

```bash
# 1. 拉模型（远程本机 Ollama）
docker compose exec ollama ollama pull qwen3.5:4b
docker compose exec ollama ollama pull bge-m3

# 2. 迁移租户（SQLite→PG，或用 /api/v1/auth/register 重注册）
#    向量库用 seed 重建（server 模式）：
docker compose exec backend python scripts/seed_knowledge.py --replace
docker compose exec backend python scripts/seed_jtg5310_full.py --replace

# 3. 启动
docker compose up -d --build
```

## 四、验证清单（本地已在 Ubuntu 22.04 实测通过）
```bash
curl http://127.0.0.1:11434/api/tags        # Ollama 模型
curl http://127.0.0.1:6333/collections      # Qdrant server
curl http://127.0.0.1:8000/health           # 后端
curl http://127.0.0.1/api/v1/auth/tenants   # 前端反代 + PG 租户
curl -X POST http://127.0.0.1:8000/api/v1/ask -H 'Content-Type: application/json' \
  -d '{"query":"沥青路面龟裂120平米如何养护","tenant_id":1}'
```

---

## 五、安全与生产化（必做）
1. `__CHANGE_ME__` 全改强密码；`pg_hba.conf` 只放行内网/本机（勿 `0.0.0.0/0`）。
2. 防火墙只开放 `80`（前端对外）；`11434`/`6333`/`5432`/`8000` 仅内网。
3. `docker-compose up -d` + 远程 systemd 加 `restart: always` 崩溃自恢复。
4. 备份：`docker compose` 数据卷目录 + `pg_dump` + 模型目录。
5. 对外加 HTTPS（域名 + Let's Encrypt）。

---

## 六、注意事项
- 远程剩 53GB：模型(4.5G) + 镜像/容器 + 数据，够用；但整套长期数据增长或换 qwen3.5:9b(约 6-7GB) 时空间变紧，建议留意。
- 远程内核 3.10：Ubuntu 22.04 容器共享该内核，绝大多数应用无碍；个别需新内核特性（如 io_uring）的要实测。
- 未对远程做任何操作；以上为可执行配置与本地实测依据。
