# 镜像构建与上传部署（deploy/images）

把**后端 + 前端**做成镜像，本机构建并导出 tar，服务器 `docker load` 后直接 `run`。
适用于：服务器不便联网/pip 构建、需要版本固化与秒级回滚、或离线交付。

---

## 1. 一键构建（本机）

```powershell
pwsh deploy/images/build.ps1                 # tag 用当天日期
pwsh deploy/images/build.ps1 -Tag 20260916   # 指定 tag
pwsh deploy/images/build.ps1 -SkipWeb        # 只做后端
```

脚本会：构建后端镜像 → 校验依赖可导入 → 构建前端镜像 → 导出 tar 到 `local/images/`（`local/` 已 git 忽略）。

**已实测产物（2026-09-16）**：

| 文件 | 体积 | 内容 |
|---|---|---|
| `local/images/maintain-backend-py312-20260916.tar` | **205.8 MB** | 代码 + Python 3.12 + 全部依赖 |
| `local/images/maintain-web-20260916.tar` | **28.4 MB** | nginx:alpine + dist + nginx.conf |
| `local/images/qdrant-v1.10.1.tar` | **72.6 MB** | 向量库（可选，服务器能拉则不用传） |

> 镜像内层是 **gzip 压缩 + 保留旧版 `manifest.json`**，且构建时加了 `--provenance=false --sbom=false` 去掉 attestation，
> 因此**兼容服务器上的 Docker 20.10**（已本地 `docker load` 回环验证通过）。

## 2. 上传到服务器

```powershell
python "local\脚本\tools\ssh_run.py" --put local\images\maintain-backend-py312-20260916.tar "~/maintain/images"
python "local\脚本\tools\ssh_run.py" --put local\images\maintain-web-20260916.tar            "~/maintain/images"
# qdrant 仅在服务器拉不到镜像时才需要
python "local\脚本\tools\ssh_run.py" --put local\images\qdrant-v1.10.1.tar                   "~/maintain/images"
```
> ⚠️ 需用户当轮明确授权才可连接该服务器（见技能 `maintain-saas-deploy` §0）。

## 3. 服务器上部署（管理员执行）

```bash
docker load -i ~/maintain/images/maintain-backend-py312-20260916.tar
docker load -i ~/maintain/images/maintain-web-20260916.tar
docker images | grep maintain                 # 确认 tag

docker network create maintain-net

# 向量库（服务器能拉就 docker pull qdrant/qdrant:v1.10.1）
docker run -d --name maintain-qdrant --restart unless-stopped --network maintain-net \
  -p 127.0.0.1:6333:6333 -v ~/maintain/qdrant_storage:/qdrant/storage \
  --memory=4g --log-opt max-size=50m --log-opt max-file=3 qdrant/qdrant:v1.10.1

# 模型（拉不到就按需搬运 ollama 镜像；模型必须在容器内 pull）
docker run -d --name maintain-ollama --restart unless-stopped --network maintain-net \
  -p 127.0.0.1:11434:11434 -v ~/maintain/ollama_models:/root/.ollama \
  -e OLLAMA_KEEP_ALIVE=5m --memory=8g ollama/ollama
docker exec maintain-ollama ollama pull bge-m3

# 后端（镜像内已含代码；只需挂种子目录）
docker run -d --name maintain-backend --restart unless-stopped \
  --network maintain-net --add-host=host.docker.internal:host-gateway \
  -p 8000:8000 -v ~/maintain/data:/opt/maintain/data:ro \
  --env-file ~/maintain/env.prod --env-file ~/maintain/secret.env \
  --memory=2g --log-opt max-size=50m --log-opt max-file=3 \
  maintain/backend:py312-20260916

# 前端（镜像内已含 dist 与 nginx.conf）
docker run -d --name maintain-web --restart unless-stopped --network maintain-net \
  -p 8090:80 --log-opt max-size=20m --log-opt max-file=3 maintain/web:20260916
```

> 后端容器里代码位于 `/opt/maintain/maintain-saas`，种子挂在同级的 `/opt/maintain/data`，
> 所以 seed 脚本无需额外参数；也可用环境变量 `SEED_DATA_DIR` 显式指定。
> 数据初始化命令：`docker exec -w /opt/maintain/maintain-saas maintain-backend python scripts/seed_knowledge.py --replace` 等（见部署文档 §八）。

## 4. 发版与回滚

| 场景 | 做法 |
|---|---|
| 改后端代码 | `build.ps1 -Tag 新日期` → 上传 → `docker stop/rm maintain-backend` → 用新 tag `run`（旧容器/镜像保留） |
| 改前端 | 同上，只传 28 MB 的 web 镜像 |
| 回滚 | 用**上一个 tag** 直接 `docker run`，秒级恢复 |
| 只改配置 | 改 `env.prod`/`secret.env` → `docker restart maintain-backend`（不必重打镜像） |

## 5. 与"服务器本地构建/挂载代码"方式的取舍

| 维度 | 镜像方式（本目录） | 服务器构建 + 挂载代码 |
|---|---|---|
| 上传量 | 后端 206 MB / 前端 28 MB | 几 MB（仅代码与 dist） |
| 服务器要求 | 只需 Docker（离线可用） | 需能访问镜像站 + pypi |
| 环境一致性 | 最强（依赖与代码全固化） | 强（依赖在镜像、代码挂载） |
| 回滚 | 秒级切 tag | 覆盖代码 + 重启 |
| 日常小改 | 需重打重传 | 只传 MB 级文件 |

推荐：**首装与大版本用镜像方式**；日常小改可继续镜像方式（省心）或改挂载方式（省流量）。
