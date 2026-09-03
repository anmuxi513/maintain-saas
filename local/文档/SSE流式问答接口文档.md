# SSE 流式问答接口文档（/api/v1/ask/stream）

> 适用：本地部署 Ubuntu 版前端 `http://127.0.0.1:8090`（nginx 反代）或后端直连 `http://127.0.0.1:8001`
> 用于其它前端项目/客户端联调「打字机」流式问答。

---

## 一、接口概览

| 项 | 值 |
|---|---|
| URL | `POST /api/v1/ask/stream` |
| 完整地址 | `http://127.0.0.1:8090/api/v1/ask/stream` |
| 请求方法 | `POST` |
| Content-Type | `application/json` |
| 响应类型 | `text/event-stream`（SSE） |
| 认证 | 无（仅租户级隔离；生产建议加 JWT） |
| 跨域 | ✅ 已开启（`allow_origins=["*"]`） |

> ⚠️ 因为要带 body、且是 POST，**浏览器原生 `EventSource` 不支持**，必须用 `fetch` + `ReadableStream` 手动解析（见第四节）。

---

## 二、请求体（JSON）

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `query` | string | 是 | — | 病害问题，如 `"沥青路面龟裂120平米如何养护"` |
| `tenant_id` | int \| string | 否 | `1` | 租户 id 或 code（如 `1`、`muni3`、`yh_99`）；服务端映射到该租户向量集合 |

示例：
```json
{ "query": "沥青路面龟裂120平米如何养护", "tenant_id": 1 }
```

---

## 三、响应格式（SSE 事件流）

每条消息为：`event: <事件名>\ndata: <JSON>\n\n`（空行分隔）。共 3 类事件，按顺序出现：

### 1. `event: search`（检索命中，先发一次）
data 为对象：
```json
{
  "general_hits": [ {"text":"...","score":0.66,"payload":{...,"ref":"general-3",...}} ],
  "tenant_hits":  [ ... ],
  "full_hits":    [ ... ],
  "price_standard": "细目清单标准价：...",
  "search_latency_s": 0.28,
  "model": "qwen3:1.7b"
}
```
- `general_hits`/`tenant_hits`/`full_hits`：检索到的规范/租户案例/全文库命中，每项含 `text`、`score`、`payload`。
- `search_latency_s`：检索耗时。

### 2. `event: token`（LLM 生成增量，可多条）
data 为**JSON 编码的字符串**（增量片段）：
```
data: "裂缝灌缝"
data: " + 封层"
...
```
> ⚠️ 注意：token 的 data 是**字符串**，不是对象。需 `JSON.parse(data)` 得到文本后拼接，实现打字机。

### 3. `event: done`（完成，最后一条）
data 为对象：
```json
{
  "answer": "建议方案：裂缝灌缝...\n预估维修金额：...",
  "eval_tokens": 104,
  "llm_latency_s": 5.0,
  "model": "qwen3:1.7b"
}
```
- `answer`：完整回答文本。
- `eval_tokens` / `llm_latency_s`：生成 token 数 / 生成耗时。
- `model`：实际模型。

### 响应流示意
```
event: search
data: {"general_hits":[...], ...}

event: token
data: "建议方案"

event: token
data: "：裂缝灌缝"

event: done
data: {"answer":"建议方案：裂缝灌缝...","eval_tokens":104,...}
```

---

## 四、联调示例

### 4.1 用 curl（快速验证）
```bat
:: body.json（UTF-8）：{"query":"沥青路面龟裂120平米如何养护","tenant_id":1}
curl -N -X POST http://127.0.0.1:8090/api/v1/ask/stream ^
  -H "Content-Type: application/json" --data-binary @body.json
```

### 4.2 前端（Vue / 原生 JS）完整调用
```js
async function askStream(query, tenantId = 1) {
  const res = await fetch('http://127.0.0.1:8090/api/v1/ask/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, tenant_id: tenantId }),
  });
  if (!res.ok) throw new Error('HTTP ' + res.status);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let answer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let idx;
    while ((idx = buffer.indexOf('\n\n')) >= 0) {      // 每个事件以空行结束
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);

      let evType = null, evData = null;
      for (const line of raw.split('\n')) {
        if (line.startsWith('event:')) evType = line.slice(6).trim();
        else if (line.startsWith('data:')) evData = line.slice(5).trim();
      }
      if (!evType) continue;

      const parsed = JSON.parse(evData);              // 统一 parse
      if (evType === 'search') {
        console.log('检索命中', parsed.general_hits, parsed.tenant_hits);
      } else if (evType === 'token') {
        answer += parsed;                             // token 是字符串，直接累加
        appendText(answer);                           // 你的页面打字机渲染
      } else if (evType === 'done') {
        console.log('完成', parsed.answer, parsed.eval_tokens, parsed.model);
      }
    }
  }
  return answer;
}
```

---

## 五、注意事项 / 避坑

1. **必须用 fetch + ReadableStream，不能用 `EventSource`**（后者只支持 GET，不支持 POST）。
2. **token 的 data 是字符串**（JSON 编码），`JSON.parse` 后是文本，要 `+=` 累加实现打字机。
3. **search/done 的 data 是对象**，`JSON.parse` 后可直接访问字段。
4. **编码**：请求体用 UTF-8；中文直接传即可。
5. **分块累积**：SSE 可能一条消息被拆到多个 `value` 块，务必用 `buffer` 缓存直到 `\n\n` 再解析，别用 `\n` 单行判断。
6. **错误处理**：`!res.ok` 抛错；done 前若流断开（如 900s 超时），按未完成处理。
7. **`model`**：真实生成模型以 `search`/`done` 里的 `model` 为准（当前 `qwen3:1.7b`）。
8. **地址**：跨设备联调时把 `127.0.0.1` 换成宿主局域网 IP（如 `http://192.168.1.5:8090/...`）。

---

## 六、常见问题

**Q：为什么收不到 token，直接 search 后就是 done？**
A：若生成很快（qwen3:1.7b 约 6s），仍是逐 token 返回，只是块小；检查是否按 `\n\n` 分事件、token 用 `+=` 累加。

**Q：跨域报错？**
A：后端已开 CORS。若你改了前端地址不在同一源，确认用的是 `8090`（Ubuntu 版，已开 CORS）。

**Q：怎么判断问答完成？**
A：收到 `event: done` 即完成；其 `answer` 为最终全文，`eval_tokens`/`llm_latency_s` 为统计。

**Q：SSE 会一直连着吗？**
A：不会。生成完发 `done` 后服务端关闭流（`reader.read()` 得 `done: true`）。

---

> 联调用的完整接口清单（注册/导入/细目/规划等）见《API接口使用指南.md》。本文件聚焦 SSE 流式问答。
