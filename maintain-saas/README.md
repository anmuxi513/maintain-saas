# 养护管理 SaaS（本地化 RAG 系统）

基于 ProcessOn 思维导图《养护建议模型》需求实现的养护管理 RAG SaaS 系统。全部组件本地部署：本地大模型推理 + 本地向量库 + 多租户隔离，数据不上传。

## 技术栈

| 组件 | 选型 | 说明 |
|---|---|---|
| LLM | qwen3.5:4b（Ollama） | CPU 实测 7-9 tok/s，关闭思考模式 |
| Embedding | bge-m3（Ollama） | 1024 维，中文效果好 |
| 向量库 | Qdrant（开发期 LocalMode） | 生产可切服务器模式 |
| 业务后端 | FastAPI + uvicorn | Python 3.12 |
| 元数据 | SQLite（开发期） | 生产可切 PostgreSQL |
| 前台 | 待开发（步骤4） | — |

## 目录结构

```
maintain-saas/
├── app/
│   ├── main.py                    # FastAPI 入口（全部 API）
│   ├── config.py                  # 配置（模型/端口/阈值/集合名）
│   ├── db.py                      # SQLite 元数据层（租户表）
│   ├── services/
│   │   ├── embed.py               # bge-m3 向量化封装
│   │   ├── retrieval.py           # Qdrant 双库检索
│   │   ├── ask_pipeline.py        # 提问编排（检索→提示词→生成）
│   │   └── import_excel.py        # Excel 台账导入
│   └── prompts/system_prompt.txt  # 系统提示词（思维导图版）
├── scripts/
│   ├── seed_knowledge.py          # 通用库+租户案例种子入库
│   └── make_excel_template.py     # 生成 Excel 导入模板
├── data/                          # SQLite 库 + 向量库持久化 + Excel 模板
└── README.md
```

---

## 一、环境准备

### 1. 安装 Ollama 并拉取模型

Ollama 官方安装器在本机可能静默失败，推荐便携版：

```powershell
# 下载便携版（GitHub Releases）
# https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip
# 解压到任意目录，然后启动服务
.\ollama.exe serve        # 启动 Ollama 服务（监听 127.0.0.1:11434）

# 拉取模型（另开终端）
.\ollama.exe pull qwen3.5:4b     # LLM，约 3.4GB
.\ollama.exe pull bge-m3         # Embedding，约 1.2GB
```

### 2. 安装 Python 依赖

```powershell
python -m pip install fastapi uvicorn qdrant-client ollama pandas openpyxl numpy
```

### 3. 初始化知识库（种子数据）

```powershell
# 通用知识库种子数据在项目根目录《通用知识库种子数据.md》
python scripts/seed_knowledge.py
```

该脚本会：
- 解析通用规范种子文件 → 入库 `collection_general_maintain`（19 条）
- 模拟 4 条租户 1 案例 → 入库 `collection_tenant_1`

---

## 二、启动服务

```powershell
cd maintain-saas
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- 服务地址：http://127.0.0.1:8000
- **Swagger 接口文档**：http://127.0.0.1:8000/docs
- 健康检查：http://127.0.0.1:8000/health

---

## 三、API 接口说明

### 1. 病害提问（核心）

```
POST /api/v1/ask
Content-Type: application/json
```

**请求体**：
```json
{
  "query": "沥青路面出现龟裂，裂缝宽度3mm，面积约120平米",
  "tenant_id": 1
}
```

**响应**（完整结构化 JSON）：
```json
{
  "tenant_id": 1,
  "query": "...",
  "search_latency_s": 0.5,
  "general_hits": [...],      // 通用库检索命中
  "tenant_hits": [...],       // 租户库检索命中
  "answer": "### 病害诊断\n...",  // LLM 生成的结构化建议
  "llm_latency_s": 90.2,
  "eval_tokens": 763,
  "model": "qwen3.5:4b"
}
```

**curl 示例**：
```bash
curl -X POST http://127.0.0.1:8000/api/v1/ask \
  -H "Content-Type: application/json" \
  -d '{"query":"水泥路面坑槽40平米如何处置","tenant_id":2}'
```

### 2. 流式提问（SSE，打字机效果）

```
POST /api/v1/ask/stream
Content-Type: application/json
```

同 `/api/v1/ask` 请求体。响应为 `text/event-stream`，事件序列：
- `event: search`：检索命中结果（通用库/租户库各若干条）
- `event: token`：LLM 生成内容逐段返回（`data` 为 JSON 字符串，需 `JSON.parse`）
- `event: done`：完成事件（含完整回答、耗时、token 数）

**注意**：SSE 需要 POST（带 body），浏览器原生 `EventSource` 不支持 POST，需用 `fetch` + `ReadableStream` 解析。前端示例：

```javascript
const resp = await fetch('/api/v1/ask/stream', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ query: '沥青路面坑槽处理', tenant_id: 1 }),
});
const reader = resp.body.getReader();
const decoder = new TextDecoder();
let buffer = '';
while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, { stream: true });
  let idx;
  while ((idx = buffer.indexOf('\n\n')) >= 0) {
    const raw = buffer.slice(0, idx);
    buffer = buffer.slice(idx + 2);
    let evType = null, evData = null;
    for (const line of raw.split('\n')) {
      if (line.startsWith('event:')) evType = line.slice(6).trim();
      else if (line.startsWith('data:')) evData = line.slice(5).trim();
    }
    if (evType === 'token') appendText(JSON.parse(evData));      // 打字机
    else if (evType === 'done') finish(JSON.parse(evData));      // 完成
    else if (evType === 'search') showHits(JSON.parse(evData));  // 检索命中
  }
}
```

**curl 示例**：
```bash
curl -N -X POST http://127.0.0.1:8000/api/v1/ask/stream \
  -H "Content-Type: application/json" \
  -d '{"query":"沥青路面坑槽处理","tenant_id":1}'
```

### 3. Excel 台账导入

**下载模板**：
```
GET /api/v1/knowledge/template
```

**上传导入**（multipart）：
```
POST /api/v1/knowledge/import?tenant_id=2
Content-Type: multipart/form-data
  file: @台账.xlsx
```

响应：
```json
{
  "task_id": "f0e146b2",
  "success_rows": 4,
  "failed_rows": 0,
  "errors": [],
  "total": 4,
  "collection": "collection_tenant_2"
}
```

**查询导入任务**：
```
GET /api/v1/knowledge/import/{task_id}
```

**模板列**（11 列）：

| 项目名称 | 年份 | 路面类型 | 病害类型 | 病害等级 | 面积(m²) | 养护方案 | 施工工序 | 单价(元/m²) | 总价(元) | 备注 |
|---|---|---|---|---|---|---|---|---|---|---|

### 4. 多租户

**注册租户**（自动创建向量集合 `collection_tenant_{code}`）：
```
POST /api/v1/auth/register
```
```json
{
  "name": "市政集团第三分公司",
  "code": "muni3"
}
```

**租户列表**：
```
GET /api/v1/auth/tenants
```

**集合列表（调试）**：
```
GET /api/v1/knowledge/collections
```

---

## 四、完整使用流程（示例）

```powershell
# 1. 注册租户
curl -X POST http://127.0.0.1:8000/api/v1/auth/register ^
  -H "Content-Type: application/json" ^
  -d '{"name":"养护公司A","code":"yh_a"}'

# 2. 上传该租户的 Excel 台账（tenant_id 传 code）
curl -X POST "http://127.0.0.1:8000/api/v1/knowledge/import?tenant_id=yh_a" ^
  -F "file=@台账.xlsx"

# 3. 提问（用租户 code）
curl -X POST http://127.0.0.1:8000/api/v1/ask ^
  -H "Content-Type: application/json" ^
  -d '{"query":"沥青路面龟裂120平米，如何养护？","tenant_id":"yh_a"}'
```

---

## 五、多租户隔离说明

- 每个租户独立向量集合：`collection_tenant_{code}`（注册时自动创建）
- 提问时服务端按租户映射集合名（客户端不可指定集合）
- 通用知识库 `collection_general_maintain` 所有租户共享只读
- 造价只引用本租户历史案例；无匹配时输出"当前租户暂无该病害历史造价参考"
- 提示词强制规则（来自思维导图）：
  1. 病害等级判定优先参考通用规范
  2. 养护方案优先参考本租户历史案例
  3. 造价只能使用本租户历史数据，禁止编造/引用其他租户
  4. 固定输出结构：病害诊断/判定依据/养护方式/施工工序/参考造价/风险备注
  5. 末尾强制免责声明

---

## 六、性能参考（本机：AMD 8核16线程 / 14GB 内存 / 无独显）

| 环节 | 耗时 |
|---|---|
| 向量检索（双库） | 0.3-0.5 s |
| bge-m3 向量化（单条） | ~0.1 s |
| Excel 导入（4行） | ~1.3 s |
| LLM 生成 | 约 7-9 tok/s（单次回答 50-100s） |

> 生成慢是 CPU-only 的固有瓶颈。要提速：加内存条后上 qwen3.5:9b，或加装 NVIDIA 显卡（RTX 4060 8GB 即可显著提速）。

---

## 七、常见问题

**Q: PowerShell 调用 API 中文乱码？**
A: PowerShell 5.1 的 Invoke-RestMethod 对 UTF-8 处理有缺陷，推荐用 curl（配合 `--data-binary @body.json` 传 UTF-8 文件）或 Python requests。

**Q: Ollama 官方安装器装不上？**
A: 用 GitHub Releases 便携版 zip，解压即用，`ollama serve` 启动。

**Q: 想换 PostgreSQL / Qdrant 服务器模式？**
A: 修改 `app/config.py`：
- `DB_URL` → PostgreSQL 连接串
- `QDRANT_MODE = "server"` + `QDRANT_URL`
表结构与集合逻辑保持不变。

**Q: 切换 embedding 模型？**
A: 改 `config.py` 的 `EMBED_MODEL` 和 `EMBED_DIM`。注意维度一变，已有索引全部失效，需清空重建。
