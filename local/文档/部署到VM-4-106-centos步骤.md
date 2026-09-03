# 部署 Ubuntu 容器到 VM-4-106-centos（CentOS 7 服务器）

> 目标：把这套 Ubuntu 版（FastAPI + PG + Qdrant server + nginx）部署到 `VM-4-106-centos`（CentOS 7 / Docker 20.10.17 / 64GB / 16线程 / 磁盘只余 53GB）。
> 方案：**不重装系统**，在这台 CentOS 7 的 Docker 里跑一个 **Ubuntu 22.04 容器**，把整套部署进去。服务器原有内容不动。

---

## 第 0 步：前置确认（务必先做）
```bash
# 在服务器上确认
docker version                       # Docker 20.10.x，运行中
docker ps                            # 看现有容器
df -h /                              # 磁盘可用（应剩 53GB，够；留意别跑 9b 大模型）
free -h                              # 内存 64GB，富余
# ⚠️ 确认那 232GB 已用空间是什么，避免冲突
```

---

## 第 1 步：在服务器准备目录
```bash
sudo mkdir -p /opt/maintain && sudo chown $USER /opt/maintain
cd /opt/maintain
```

---

## 第 2 步：上传代码与前端产物（本地工作区）
从本地打包（排除 node_modules/dist 后上传）：
```bash
# 本地 Windows：
#  services/maintain-saas/  → /opt/maintain/maintain-saas
#  frontend/dist/           → /opt/maintain/frontend/dist  (vite build 好的静态文件)
#  种子文件 data/*.md,txt   → /opt/maintain/data
```
```bash
# 服务器端确认
ls /opt/maintain/maintain-saas/app/main.py   # 应含已修复 db.py + CORS
```

---

## 第 3 步：二选一部署

### 方式 A（推荐，干净）：用 docker-compose 在服务器重建
创建 `/opt/maintain/docker-compose.yml`（见《远程Docker跑Ubuntu容器-部署配置.md》/《Ubuntu容器打包部署流程.md》），含：
- ollama / qdrant(v1.10.1) / postgres(pg16) / backend(Dockerfile) / frontend(nginx)
- 数据用 volume，`LLM_MODEL=qwen3:1.7b`，`QDRANT_MODE=server`，`DB_URL=postgresql://...`
```bash
cd /opt/maintain
docker compose up -d --build
```

### 方式 B（快）：把本地已部署镜像搬过去（docker save/load）
```bash
# 本地导出（~2.6GB）
docker save maintain/ubuntu-deploy:v1 -o ubuntu-deploy.tar
scp ubuntu-deploy.tar user@VM-4-106-centos:/opt/      # 或移动硬盘

# 服务器导入 + 运行
docker load -i /opt/ubuntu-deploy.tar
docker run -d --name maintain-ubuntu -p 5432:5432 -p 8090:80 -p 8001:8000 maintain/ubuntu-deploy:v1 sleep infinity
# 再拉起容器内服务（PG/Qdrant/后端/nginx，见《Ubuntu容器打包部署流程.md》第二节）
```

---

## 第 4 步：模型 + 数据初始化
```bash
# 拉模型（qwen3:1.7b 约1.4GB + bge-m3 约1.2GB；若方式A在容器内拉，方式B用宿主或容器内）
ollama pull qwen3:1.7b
ollama pull bge-m3

# 若方式是 A（新库空）：初始化向量库
docker compose exec backend python scripts/seed_knowledge.py --replace
docker compose exec backend python scripts/seed_jtg5310_full.py --replace

# 租户：/api/v1/auth/register 重注册，或用 migrate_tenants.py 迁 SQLite→PG
```

---

## 第 5 步：端口与防火墙
```bash
# 只对外开放前端（80/8090），其余仅内网
sudo firewall-cmd --permanent --add-port=80/tcp && sudo firewall-cmd --reload
# 或 sudo ufw allow 80/tcp
```
> `5432`/`6333`/`11434`/`8000` 仅供内网，勿暴露公网。

---

## 第 6 步：验证
```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1/api/v1/auth/tenants
curl http://127.0.0.1:6333/collections
curl -X POST http://127.0.0.1:8000/api/v1/ask -H 'Content-Type: application/json' \
  -d '{"query":"沥青路面龟裂120平米如何养护","tenant_id":1}'    # 应 ~6s 出答案
curl -I http://127.0.0.1/       # 前端
```

---

## ⚠️ 关键提醒
1. **宿主内核 3.10**：Ubuntu 容器共享该内核。绝大多数应用（Python/PG/Qdrant/Ollama）没问题；个别需新内核特性（如 io_uring）需实测——Ollama 在旧内核上需 `--cpu` 等兼容参数。
2. **Qdrant 用 v1.10.1**（Ubuntu 22.04 glibc 2.35 + 服务器 glibc 2.17 场景）。
3. **db.py 用修复版** + **main.py 已加 CORS**。
4. **磁盘剩 53GB**：模型(2.6G)+镜像/容器+数据，够；但跑大台账/大模型会紧。
5. **Ollama 建议在服务器本机（非容器）跑**，避免内核兼容问题；容器后端用 `OLLAMA_HOST=http://host容器IP或服务器IP:11434` 连接。
6. 该服务器**有你原有内容**（232GB），部署**不删不改**它们，只是新增容器。

---

> 部署到内网访问：前端 `http://服务器IP:80`（或方式B的 `:8090`）；其它设备经局域网访问。
