# 问答流式接口文档（SSE）· 供外部前端项目对接

> 服务地址（局域网/内网）：`http://192.168.203.192:8090`（生产 nginx，`/api` 已反代后端且 `proxy_buffering off`，SSE 可实时）
> 直连后端（调试用）：`http://192.168.203.192:8001`
> 鉴权：当前无（内网信任域）；CORS 已开放（`Access-Control-Allow-Origin: *`，无 Cookie）
> 更新日期：2026-09-04

## 1. 接口总览

| 接口 | 方法 | 说明 |
|---|---|---|
| `/api/v1/ask/stream` | POST | **SSE 流式问答**（推荐；逐 token 输出，可做打字机效果） |
| `/api/v1/ask` | POST | 非流式问答（一次返回完整 JSON，字段与流式 done 一致） |

## 2. 请求

- URL：`http://192.168.203.192:8090/api/v1/ask/stream`
- Header：`Content-Type: application/json; charset=utf-8`（中文必须 UTF-8）
- Body（JSON）：

```json
{
  "query": "沥青路面坑槽加沉陷，面积约200平方米，怎么处理？",
  "tenant_id": "ysdlyh",
  "mode": "fast",
  "llm_provider": "deepseek"
}
```

### 字段说明

| 字段 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `query` | 是 | — | 问题描述（病害 + 面积等），UTF-8 |
| `tenant_id` | 否 | `1` | 租户标识。**用租户编码（code）传字符串**，如 `"ysdlyh"`/`"szcar"`/`"hhygsSaas"`；服务端按 code 解析到其专属向量集合，数据隔离 |
| `mode` | 否 | `"full"` | `"full"`=全量详细；`"fast"`=养护专家速答（详见 §5 档位） |
| `llm_provider` | 否 | `"local"` | `"local"`=本地模型（免费不出网）；`"deepseek"`=DeepSeek v4-flash 云端（质量高、快，**问题与检索资料会发送至云端并计费**） |

## 3. 响应（SSE 格式）

`Content-Type: text/event-stream`。事件类型：`search` → 若干 `token` → `done`（可能中途连接中断=错误）。

### 3.1 `search` 事件（检索完成，先到）
```json
{
  "general_hits": [{"text":"…","score":0.72,"payload":{...}}],
  "tenant_hits": [],
  "full_hits": [{"text":"…","score":0.56,"payload":{...}}],
  "price_standard": "细目清单标准价：…",
  "search_latency_s": 1.2,
  "mode": "fast",
  "provider": "deepseek",
  "model": "deepseek-v4-flash"
}
```
| 字段 | 说明 |
|---|---|
| general/tenant/full_hits | 通用知识 / 本租户台账 / 规范全文 命中（text 为正文、score 为相似度） |
| price_standard | 细目清单标准价上下文（可能为空串） |
| search_latency_s / provider / model | 检索耗时 / LLM 来源 / 模型名 |

### 3.2 `token` 事件（多次）
```json
{ "…": "…" }
```
> 实际为 `event: token` + `data: "增量文本片段"`（data 是**字符串**，需累加）。

### 3.3 `done` 事件（结束）
```json
{
  "answer": "建议方案：…\n\n预估维修金额：约 24700.0 元（单价123.5元/m² × 200.0㎡）\n\n> 造价来自历史市场行情价格参考…",
  "price_amount": "约 24700.0 元（单价123.5元/m² × 200.0㎡）",
  "price_standard": "",
  "level": "full",
  "upgraded": true,
  "mode": "fast",
  "model": "deepseek-v4-flash",
  "eval_tokens": 0,
  "llm_latency_s": 9.8,
  "evidence": {"score": 0.05, "band": "weak", "basis": ["规范全文命中"], "same_n": 0, "case": null}
}
```
| 字段 | 说明 |
|---|---|
| `answer` | **最终回答（Markdown 三段式）**：建议方案 / 预估维修金额 / 免责声明。金额由程序权威计算并写入，模型不报价 |
| `price_amount` | 程序化金额文本（无匹配时为 `"待现场踏勘后确定"`） |
| `level` | 实际档位：`fast_l0/l1/l2`、`full`、`refuse`（见 §5） |
| `upgraded` | 速答是否发生自动升级 |
| `evidence` | 证据强度：`band ∈ strong/mid/weak/zero`，`score` 0~1，`basis` 依据说明 |
| `model` / `llm_latency_s` | 实际模型 / LLM 生成耗时（秒） |

## 4. 错误处理
- HTTP 4xx：body 为 JSON `{"detail":"…"}`（租户不存在/参数错误等）。
- 流中途异常（模型超时/网络）：连接断开，无 `done`；客户端应做超时与断流兜底。
- 调用前建议先 `GET http://192.168.203.192:8090/health`（`{"status":"ok"}`）确认可用。

## 5. 档位与模型语义（重要）

**mode=fast（速答）五档自动梯级**（同一回答只落一档，见 `done.level`）：
| level | 含义 | 行为 |
|---|---|---|
| `fast_l0` | 命中租户历史案例 | 秒回（程序化），方案+金额同源 |
| `fast_l1` | 命中通用知识工艺句 | 秒回 |
| `fast_l2` | 模型限幅短答 | 无现成工艺时生成一句话方案 |
| `full` | 自动升级全量 | 依据不足/复杂问题 → 详细回答（含 `upgraded:true` 可提示用户） |
| `refuse` | 拒答引导 | 完全无依据时明确"未检索到资料"，建议导入台账 |

- 金额永远程序计算（租户历史单价 → 细目标准价 → 待现场踏勘），不会由 AI 编价。
- 租户**未导入台账**时：检索通用规范 → 通常落到 `full`（weak 证据）也能正常作答。

## 6. 客户端示例

### curl（验证）
```bash
curl -N -X POST "http://192.168.203.192:8090/api/v1/ask/stream" \
  -H "Content-Type: application/json; charset=utf-8" \
  -d '{"query":"沥青路面坑槽，面积约40平方米，费用？","tenant_id":"ysdlyh","mode":"fast","llm_provider":"local"}'
```

### 前端 fetch（JS，SSE 解析）
```js
async function askStream(body) {
  const resp = await fetch('/api/v1/ask/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);
  const reader = resp.body.getReader();
  const dec = new TextDecoder();
  let buffer = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const raw = buffer.slice(0, idx); buffer = buffer.slice(idx + 2);
      let ev = null, data = null;
      for (const line of raw.split('\n')) {
        if (line.startsWith('event:')) ev = line.slice(6).trim();
        else if (line.startsWith('data:')) data = line.slice(5).trim();
      }
      if (ev && data !== null) {
        if (ev === 'search') console.log('检索命中', JSON.parse(data));
        else if (ev === 'token') appendText(JSON.parse(data));   // data 为字符串片段
        else if (ev === 'done') { const d = JSON.parse(data); finish(d.answer); }
      }
    }
  }
}
askStream({ query: '沥青路面龟裂，面积约85平方米，费用？', tenant_id: 'ysdlyh', mode: 'fast', llm_provider: 'deepseek' });
```

### Python
```python
import json, requests
r = requests.post('http://192.168.203.192:8090/api/v1/ask/stream',
    json={"query":"水泥路面坑槽，面积约40平方米，费用？","tenant_id":"ysdlyh","mode":"fast"},
    stream=True, timeout=300)
for line in r.iter_lines(decode_unicode=True):
    if not line or not line.startswith('data:'): continue
    data = json.loads(line[5:])
    print(data)   # token 为字符串；done 为对象
```

## 7. 备注
- 可用租户编码清单（29 个）：`ysdlyh crswi atsglj szcar sz-saas hhygsSaas qhsgs dcsws hbsjkSaas ptgsdSaaS xtjtj jxjt saas hbpkSaas xdlqSaas zundajs hbjtSaas blcd fjptgsSaas dkjsSaas zjrtSass xjkdl hneg btjsSaas cqjljt shcySaas hnegtest testgs gxbtgsSaas`
- 另一个数据类只读接口（页面生成/展示用）：`/api/v1/auth/tenants`（租户列表）、`/api/v1/knowledge/points`（向量点，含 keyword 过滤）、`/api/v1/knowledge/collections`。
- 若部署环境变化（换 IP/域名），把 §1 地址替换即可，接口路径不变。

## 8. 跨域与"浏览器允许提示"说明（同事前端对接必读）
现象：同事前端调用时浏览器弹"是否允许访问本地网络/此网站访问"提示或被拦截。
原因：其页面为 **HTTPS 或公网源**，访问本内网 IP（192.168.203.192）触发浏览器 **Private Network Access / 本地网络访问** 预检；以及可能的 **混合内容** 拦截。
处理（三选一，按推荐排序）：
1. **同域部署（最稳，推荐）**：把同事前端页面也放到本服务同一 nginx（或由我们 nginx 反代它的 `/api`），请求写相对路径 `/api/v1/ask/stream` → 无跨域、无 PNA、无混合内容，永无提示。
2. **后端已放行 PNA**：服务端 CORS 已开启 `allow_private_network`（OPTIONS 预检返回 200 且含 `Access-Control-Allow-Private-Network: true`）。跨域直接调用需满足：
   - 页面协议与接口一致：接口是 `http://`，**页面也要用 `http://`**（HTTPS 页面调 HTTP 接口属混合内容，会被浏览器另拦截）；
   - 请求不携带凭证（fetch 默认不带即可）。
3. 若必须 HTTPS 页面调用：需要给本服务 nginx 配置 HTTPS（自签证书内网可用），可另提需求处理。
> 仍弹提示时，请提供：同事前端页面的**完整 URL（协议+域名）**与浏览器控制台 Network 中该请求的状态/错误，便于精准定位。
