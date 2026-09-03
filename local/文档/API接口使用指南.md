# 本地部署服务 — API 接口使用指南（Ubuntu 版）

> 基础地址：`http://127.0.0.1:8090/api`  （前端 nginx 反代到容器内后端 :8000）
> 若前端不想经过，可直连后端：`http://127.0.0.1:8001`（宿主 8001 → 容器 8000）
> 本系统**目前无登录认证**（仅租户级数据隔离）。生产建议后续加 JWT。

---

## 一、接口速查表

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/auth/tenants` | 租户列表 |
| POST | `/api/v1/auth/register` | 注册租户（自动建向量集合） |
| POST | `/api/v1/ask` | 病害问答（非流式） |
| POST | `/api/v1/ask/stream` | 病害问答（SSE 流式/打字机） |
| GET | `/api/v1/knowledge/template` | 下载 Excel 台账导入模板 |
| POST | `/api/v1/knowledge/import?tenant_id=xx` | 上传 Excel 台账（向量化入库） |
| GET | `/api/v1/knowledge/import/{task_id}` | 查询导入任务状态 |
| GET | `/api/v1/knowledge/collections` | 向量集合列表 |
| GET | `/api/v1/knowledge/points?collection=xx` | 某集合的数据点（浏览向量库） |
| GET | `/api/v1/knowledge/price-items?keyword=xx` | 细目清单查询 |
| POST | `/api/v1/planning/analyze` | 养护需求分析 |
| POST | `/api/v1/planning/projects` | 需求→工程项目库 |
| GET | `/health` | 后端健康检查（需用 8001 直连，见注③） |

---

## 二、常用接口用法（curl 示例，Windows cmd 下用）

> ⚠️ POST 带中文 body 时，Windows PowerShell 容易乱码，**用 JSON 文件 + `--data-binary @文件` 最稳**。

### 1. 查租户
```bat
curl http://127.0.0.1:8090/api/v1/auth/tenants
```

### 2. 注册新租户
```bat
curl -X POST http://127.0.0.1:8090/api/v1/auth/register ^
  -H "Content-Type: application/json" ^
  -d "{\"name\":\"某养护公司\",\"code\":\"yh_99\"}"
```

### 3. 病害问答（核心，非流式）
```bat
:: 先写请求体文件 body.json（UTF-8），内容：
:: {"query":"沥青路面龟裂120平米如何养护","tenant_id":1}
curl -X POST http://127.0.0.1:8090/api/v1/ask ^
  -H "Content-Type: application/json" ^
  --data-binary @body.json
```
返回例：
```json
{"tenant_id":1,"query":"...","general_hits":[...],"tenant_hits":[...],
 "answer":"建议方案：...\n预估维修金额：...","model":"qwen3:1.7b", ...}
```

### 4. 流式问答（SSE 打字机）
```bat
curl -N -X POST http://127.0.0.1:8090/api/v1/ask/stream ^
  -H "Content-Type: application/json" --data-binary @body.json
```
事件：`event: search` → 多个 `event: token` → `event: done`。

### 5. 下载 Excel 模板 / 上传台账
```bat
curl -o template.xlsx http://127.0.0.1:8090/api/v1/knowledge/template
curl -X POST "http://127.0.0.1:8090/api/v1/knowledge/import?tenant_id=yh_99" ^
  -F "file=@台账.xlsx"
```

### 6. 细目清单查询
```bat
curl "http://127.0.0.1:8090/api/v1/knowledge/price-items?keyword=龟裂"
curl "http://127.0.0.1:8090/api/v1/knowledge/price-items?chapter=3"
```

### 7. 养护规划
```bat
curl -X POST http://127.0.0.1:8090/api/v1/planning/analyze ^
  -H "Content-Type: application/json" ^
  -d "[{\"seg_id\":\"S1\",\"road_class\":\"二级\",\"road_type\":\"沥青\",\"length_km\":10,\"pci\":72}]"
```

---

## 三、完整使用流程（演示）

```bat
:: 1) 注册租户（自动建 collection_tenant_yh_99）
curl -X POST http://127.0.0.1:8090/api/v1/auth/register ^
  -H "Content-Type: application/json" -d "{\"name\":\"养护公司A\",\"code\":\"yh_99\"}"

:: 2) 上传该租户台账（Excel 11 列）
curl -X POST "http://127.0.0.1:8090/api/v1/knowledge/import?tenant_id=yh_99" -F "file=@台账.xlsx"

:: 3) 用该租户提问
curl -X POST http://127.0.0.1:8090/api/v1/ask ^
  -H "Content-Type: application/json" --data-binary @body.json
   (body.json: {"query":"沥青路面龟裂120平米怎么养护","tenant_id":"yh_99"})
```

---

## 四、注意事项

1. **中文 body 编码**：Windows 下用 `--data-binary @file.json` + UTF-8 文件，避免 PowerShell 中文乱码。
2. **tenant_id 说明**：可以是数字 id 或租户 **code**（如 `1`、`muni3`、`yh_99`），服务端自动映射到对应向量集合。
3. **/health 走 nginx 会返回前端 HTML**（不在 /api/ 反代内），要看后端健康用 `http://127.0.0.1:8001/health`。且 health 里的 `llm` 字段是写死的显示值，不代表实际模型；实际模型看问答返回的 `model` 字段。
4. **无认证**：当前仅租户级隔离，接口可匿名调用（本地/内网）。生产需加认证。
5. 问答较慢阶段已优化为 `qwen3:1.7b`，完整问答约 6 秒；流式则打字机输出。
