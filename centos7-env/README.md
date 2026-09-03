# 本地 CentOS 7 复现环境 — 使用说明（方案 A：Docker 容器）

> 参照服务器：`121.5.114.184:22222`
> 服务器环境：CentOS Linux 7 (Core)，内核 3.10，Docker 20.10.17，Python 3.6.8，账号 easyits

## 一、本方案说明

- 在**本地 Windows** 上通过 Docker 运行 CentOS 7 容器，用于验证 Docker 镜像/容器类部署。
- **不会**对远程服务器 `121.5.114.184` 做任何修改，它仅作为环境参照。
- 与服务器的差异：容器共享本机内核（非 3.10），其余软件层（glibc 2.17、Python 3.6.8、yum 源、目录结构）一致。

## 〇、当前状态（已就绪）

| 项目 | 状态 |
|---|---|
| Docker Desktop 4.88.1 + WSL2 | ✅ 已安装运行 |
| 镜像 `centos7-local:1.0` | ✅ 已构建 |
| 容器 `centos7-dev`（hostname: VM-4-106-centos） | ✅ 运行中 |
| 端口映射 | 8080 → 容器 80 |
| 端到端演练 | ✅ 容器内 easyits 启动服务，Windows 访问 `http://127.0.0.1:8080/` 成功 |

**快速进入容器：**
```powershell
docker exec -it centos7-dev bash               # root 进入
docker exec -it -u easyits centos7-dev bash    # 以 easyits 进入
```

## 二、使用方法

### 1. 构建镜像

```powershell
cd C:\Users\cc\Desktop\CC\养护管理模型\centos7-env
docker build -t centos7-local:1.0 .
```

### 2. 启动容器（交互式）

```powershell
docker run -it --name centos7-dev --hostname VM-4-106-centos centos7-local:1.0 /bin/bash
```

进入容器后即为 root 或 easyits 用户的 CentOS 7 环境，可直接执行部署验证。

### 3. 重新进入已创建的容器

```powershell
docker start centos7-dev
docker exec -it centos7-dev /bin/bash
```

### 4. 容器内用 easyits 登录（模拟服务器账号）

```bash
su - easyits        # 容器内切换
```

### 5. 常用运维命令

```powershell
docker ps -a                    # 查看容器
docker stop centos7-dev         # 停止
docker rm centos7-dev           # 删除
```

## 三、容器内环境（与服务器对照）

| 项目 | 服务器 | 本容器 |
|---|---|---|
| 系统 | CentOS 7 | centos:7 镜像 |
| glibc | 2.17 | 2.17 ✅ |
| Python 3 | 3.6.8 | 3.6.8 ✅ |
| 账号 | easyits(1000) | easyits(1000) ✅ |
| docker 组 | gid=992 | gid=992 ✅ |
| 时区 | Asia/Shanghai | Asia/Shanghai ✅ |
| 内核 | 3.10 | 宿主内核（差异点） |

## 四、国内镜像加速（可选，加快拉取）

Docker Desktop 设置 → Docker Engine，在 json 中加入 registry-mirrors：

```json
{
  "registry-mirrors": [
    "https://docker.m.daocloud.io",
    "https://dockerproxy.com",
    "https://mirror.baidubce.com"
  ]
}
```

## 五、清理

```powershell
docker rmi centos7-local:1.0
```
