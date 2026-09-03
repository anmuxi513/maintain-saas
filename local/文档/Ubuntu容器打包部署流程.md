# Ubuntu 容器打包部署流程（养护管理 SaaS）

> 目标：把 Ubuntu 版这套（FastAPI + PG + Qdrant server + nginx）**打包成容器镜像**，并**部署**到目标环境（本机/另一台/远程）。
> 两种打包方式：
> - **方式一（推荐）：Dockerfile 标准构建** —— 可复现、干净、体积小，**数据用卷挂载**，适合正式部署/迁移。
> - **方式二：docker commit 快照** —— 把当前已部署容器打成镜像，保数据、最快，但含运行时数据、不够干净，适合"照搬现有环境"。

---

## 约定目录
```
/opt/maintain/
├── maintain-saas/        # 后端代码（含已修复 db.py / CORS 的 app/）
├── frontend/dist/        # 前端构建产物（Vite build 后的静态文件）
├── deploy/
│   ├── Dockerfile        # 后端镜像
│   ├── nginx.conf        # 前端 nginx 配置（/api 反代 + SSE）
│   └── docker-compose.yml
└── data/                 # 种子数据 *.md / *.txt（seed 用）
```

---

## 一、方式一：Dockerfile 标准构建（推荐）

### 1. 后端镜像 Dockerfile（maintain-saas）
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY maintain-saas/ /app/
# 注：db.py 已是修复版（PG cursor + RealDictCursor）；main.py 已加 CORS
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
    fastapi uvicorn qdrant-client==1.10.1 ollama pandas openpyxl numpy psycopg2-binary
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
```
> Python 3.12 用官方镜像（避免在容器里 micromamba，更干净）。若要用项目里的 micromamba 环境则不同（见方式二说明）。

### 2. nginx 配置（deploy/nginx.conf）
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

### 3. docker-compose.yml（编排 5 服务，数据全部用卷）
```yaml
services:
  ollama:
    image: ollama/ollama:latest
    ports: ["11434:11434"]
    volumes: [ollama_models:/root/.ollama]
  qdrant:
    image: qdrant/qdrant:v1.10.1        # 版本：Ubuntu 22.04 glibc 2.35 需 v1.10.1
    ports: ["6333:6333"]
    volumes: [qdrant_data:/qdrant/storage]
  postgres:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: maintain
      POSTGRES_PASSWORD: __CHANGE_ME__
      POSTGRES_DB: maintain
    ports: ["5432:5432"]
    volumes: [pgdata:/var/lib/postgresql/data]
  backend:
    build: ./maintain-saas
    environment:
      - OLLAMA_HOST=http://ollama:11434
      - LLM_MODEL=qwen3:1.7b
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
    ports: ["80:80"]
    depends_on: [backend]
volumes:
  ollama_models: {}
  qdrant_data: {}
  pgdata: {}
```

### 4. 构建与启动
```bash
cd /opt/maintain/deploy
docker compose build                                # 构建后端镜像
docker compose up -d                                # 启动全部

# 拉模型
docker compose exec ollama ollama pull qwen3:1.7b
docker compose exec ollama ollama pull bge-m3

# 初始化数据（seed 向量库）
docker compose exec backend python scripts/seed_knowledge.py --replace
docker compose exec backend python scripts/seed_jtg5310_full.py --replace
```

### 5. 数据迁移（若从现有 SQLite 迁到 PG）
用 `/api/v1/auth/register` 重注册租户，或按《Ubuntu22.04标准部署记录.md》的 migrate_tenants.py 迁移。

---

## 二、方式二：docker commit + save/load（照搬现有环境）

> 适用于：把我**当前已部署**的 `maintain/ubuntu-deploy:v1` 整搬到另一台机器。优点是快、保数据；缺点是镜像大、含运行数据，不「干净」。

### 1. 把当前容器打成镜像（若还没打）
```bash
docker commit maintain-ubuntu maintain/ubuntu-deploy:v1
```

### 2. 导出为 tar 包
```bash
docker save maintain/ubuntu-deploy:v1 -o ubuntu-deploy.tar
# 约 2.6GB
```

### 3. 传到目标机（scp / 移动硬盘）
```bash
scp ubuntu-deploy.tar user@目标机IP:/opt/
```

### 4. 目标机导入 + 运行
```bash
docker load -i /opt/ubuntu-deploy.tar
# 映射端口（与源一致：8090前端/8001后端/5432PG，或按需）
docker run -d --name maintain-ubuntu \
  -p 5432:5432 -p 8090:80 -p 8001:8000 \
  maintain/ubuntu-deploy:v1 sleep infinity

# 启动容器内服务（容器无 systemd，需手动拉起）
docker exec -u root maintain-ubuntu bash -c "pg_ctlcluster 14 main start"
docker exec -u root maintain-ubuntu bash -c "cd /opt/qdrant && nohup ./qdrant >/tmp/qdrant.log 2>&1 &"
docker exec -d -u root maintain-ubuntu bash -c "cd /opt/maintain/maintain-saas && env OLLAMA_HOST=http://host.docker.internal:11434 LLM_MODEL=qwen3:1.7b QDRANT_MODE=server QDRANT_URL=http://127.0.0.1:6333 DB_URL=postgresql://maintain:maintain123@127.0.0.1:5432/maintain /opt/py312/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >/tmp/backend.log 2>&1"
docker exec -u root maintain-ubuntu bash -c "nginx"
```

> ⚠️ 方式二的坑：
> - 目标机需有**能访问 Ollama** 的渠道（宿主机跑 Ollama 则用 `host.docker.internal`；否则在容器里另装 Ollama）。
> - 容器内无 systemd，每次容器重启都要手动拉起上述服务（建议封装成容器内 `start.sh` 或改造成方式一 + 复刻到宿主 systemd）。

---

## 三、对比与建议

| | 方式一 Dockerfile | 方式二 commit |
|---|---|---|
| 可复现 | ✅ 干净、可从源码重建 | ❌ 依赖当时状态 |
| 镜像体积 | 小（运行时数据分离） | 大（含数据，~2.6GB） |
| 数据持久化 | ✅ 卷挂载，重启不丢 | ⚠️ 数据在容器层，删容器即丢 |
| 适合 | 正式部署/迁移/多环境 | 快速照搬现成环境 |
| 服务托管 | 可由宿主 systemd 托管 | 需手动/脚本拉起 |

**推荐**：正式/长期/多机用**方式一**（Dockerfile + 数据卷 + compose）；只是想快速把现在这套搬到另一台验证，用**方式二**（save/load）。

---

## 四、部署到目标机后的验证
```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1/api/v1/auth/tenants
curl http://127.0.0.1:6333/collections
curl -X POST http://127.0.0.1:8000/api/v1/ask -H 'Content-Type: application/json' \
  -d '{"query":"沥青路面龟裂120平米如何养护","tenant_id":1}'   # 应 ~6s 出答案
```

---

## 五、注意事项
1. **Qdrant 版本 v1.10.1**（Ubuntu 22.04 glibc 2.35，最新版装不上）。
2. **db.py 用修复版**（PG cursor + RealDictCursor）；**main.py 已加 CORS**。
3. **数据卷**：正式部署一定要挂卷，避免 commit 那种"数据在容器层"的坑。
4. **Ollama**：可在容器内（compose 方案），也可宿主跑（则 OLLAMA_HOST 连宿主）；模型 `qwen3:1.7b` + `bge-m3`。
5. 端口按需映射，仅 `80`（前端）对外；`6333`/`5432`/`8000`/`11434` 只内网。
