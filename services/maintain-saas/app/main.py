# -*- coding: utf-8 -*-
"""FastAPI 入口：养护管理 SaaS API"""
import json
import sys
import time
import uuid
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI, File, UploadFile, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import db
from app.services import ask_pipeline
from app.services import assistant
from app.services import import_excel
from app.services import planning
from app.services import price_store
from app.services import retrieval

app = FastAPI(title="养护管理 SaaS API", version="2.1.0")

# 允许跨域，供其它前端项目调用（生产建议：把 "*" 换成具体前端源，如 http://localhost:5174）
# allow_private_network=True：外部前端（HTTPS/公网页面）访问本内网 IP 时 Chrome/Edge 会做
# Private Network Access 预检，必须放行，否则浏览器弹"是否允许访问本地网络"提示/直接拦截
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=False,  # 纯 API 不带 Cookie 凭证；False 才能用通配符 *，最不易触发 CORS 冲突
    allow_private_network=True,
)

# 启动时初始化元数据库
db.init_db()

# 公共细目清单种子化（幂等：缺失才灌入，不覆盖人工维护的数据；失败不影响启动）
try:
    _PRICE_SEED = price_store.ensure_seed()
except Exception as _e:  # pragma: no cover
    _PRICE_SEED = {"seeded": False, "error": str(_e)}

# 巡查（BVR）数据层建表 + 字典种子化（幂等；失败不影响启动）
try:
    from app.services import patrol_store as _patrol
    _PATROL_SEED = _patrol.ensure_schema()
except Exception as _e:  # pragma: no cover
    _PATROL_SEED = {"error": str(_e)}

# 卡塔尔大屏数据层建表（segment_org 管理单位 + pavement_quality 评定指标；幂等，失败不影响启动）
try:
    from app.services import cockpit_store as _cockpit_store
    _COCKPIT_SEED = _cockpit_store.ensure_schema()
except Exception as _e:  # pragma: no cover
    _COCKPIT_SEED = {"error": str(_e)}

# 静态资源（卡塔尔 CCTV 快照等）：No-Auth，供 `/api/v1/qa/facility/links` 的
# stream_url（`/static/qa-cctv/xxx.jpg`）直接取图。只挂载目录，不影响既有接口。
_STATIC_DIR = Path(__file__).resolve().parent / "static"
if _STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

# 导入任务暂存（开发期内存态；生产切 Celery/DB）
_import_tasks: dict = {}


def _sse(ev: dict) -> str:
    return f"event: {ev['event']}\ndata: {json.dumps(ev['data'], ensure_ascii=False)}\n\n"


LLM_DOWN_MSG = ("当前模型服务暂不可用（本地模型与云端模型均未就绪），已录入资料检索正常。"
                "请稍后重试，或联系管理员检查模型服务。")


def _stream_error_events(exc: Exception) -> list[dict]:
    """LLM 链路整体不可用时的兜底 SSE：给出可读提示而不是让前端看到 network error"""
    import logging
    logging.getLogger("app.ask").warning("ask/stream LLM 不可用：%s", exc)
    return [
        {"event": "token", "data": LLM_DOWN_MSG},
        {"event": "done", "data": {
            "answer": LLM_DOWN_MSG, "price_amount": "", "price_standard": "", "price_source": "",
            "eval_tokens": 0, "llm_latency_s": 0.0, "model": "unavailable",
            "mode": "full", "level": "refuse", "upgraded": True, "evidence": None,
            "provider": "local", "fallback": True,
            "provider_note": f"模型服务不可用：{type(exc).__name__}: {exc}".replace("\n", " ")[:200],
        }},
    ]


class AskRequest(BaseModel):
    query: str
    tenant_id: int | str = 1
    mode: str = "full"   # full=全量详细；fast=养护专家速答（秒回）
    llm_provider: str = "local"  # local=本地 qwen3（默认）；deepseek=DeepSeek 云端回答


class AskResponse(BaseModel):
    tenant_id: int | str
    query: str
    search_latency_s: float
    general_hits: list
    tenant_hits: list
    full_hits: list = []
    price_standard: str = ""
    price_amount: str = ""
    price_source: str = ""  # tenant_case=本租户历史案例 / tenant=本租户合同清单 / public=公共清单
    answer: str
    llm_latency_s: float
    eval_tokens: int
    model: str
    mode: str = "full"   # full / fast
    level: str = "full"  # fast_l0 / fast_l1 / fast_l2 / full / refuse（fast 自动升级后的实际档位）
    upgraded: bool = False  # fast 模式是否发生过自动升级
    evidence: dict = {}  # 证据强度 {score, band, basis, same_n, case}
    provider: str = "local"  # local / deepseek（**实际**使用的模型）
    fallback: bool = False   # 是否发生了"请求 deepseek 但自动降级到本地"
    provider_note: str = ""  # 降级说明（前端可直接提示用户）
    search_note: str = ""    # 检索通道降级说明（embedding 不可用→结构化+文本通道）


class RegisterRequest(BaseModel):
    name: str
    code: str


class UpdateTenantRequest(BaseModel):
    name: str


@app.get("/health")
def health():
    return {"status": "ok", "llm": "qwen3.5:4b", "embed": "bge-m3"}


@app.post("/api/v1/ask", response_model=AskResponse)
def ask(req: AskRequest):
    """提问（非流式）。provider 降级策略在 ask_pipeline 内统一实现：
    请求 deepseek 但 Key 缺失/调用失败 → 自动改用本地模型，响应带 provider/fallback/provider_note。"""
    try:
        return ask_pipeline.ask(req.query, req.tenant_id, mode=req.mode, provider=req.llm_provider)
    except Exception as exc:  # noqa: BLE001 —— 绝不把裸 500 抛给前端
        raise HTTPException(status_code=503, detail=LLM_DOWN_MSG) from exc


@app.post("/api/v1/ask/stream")
def ask_stream(req: AskRequest):
    """SSE 流式提问：先发 search 事件，再逐段发 token 事件，最后发 done 事件。
    生成器内部异常（例如本地 Ollama 也挂了）会转成**可读的 SSE 事件**再收尾，避免断流。

    ★ 心跳：检索 + 首 token 之间可能出现几十秒静默（本地模型更久），
    期间每 15s 发一个 `: ping` 注释帧，避免被网关（默认 60s read timeout）掐断。
    注释帧符合 SSE 规范，前端解析器会自然忽略（不产生 token/done 事件）。
    """
    import queue as _queue
    import threading as _threading

    def event_stream():
        q: "_queue.Queue" = _queue.Queue()

        def _worker():
            try:
                for ev in ask_pipeline.ask_stream(req.query, req.tenant_id, mode=req.mode,
                                                  provider=req.llm_provider):
                    q.put(_sse(ev))
            except Exception as exc:  # noqa: BLE001
                for ev in _stream_error_events(exc):
                    q.put(_sse(ev))
            finally:
                q.put(None)

        _threading.Thread(target=_worker, daemon=True).start()
        while True:
            try:
                item = q.get(timeout=15)
            except _queue.Empty:
                yield ": ping\n\n"
                continue
            if item is None:
                break
            yield item
    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ============================================================
# 通用智能问答（**直连 DeepSeek**，最简版）
#   POST /api/v1/assistant/stream   SSE：token × N → done（失败 → error 事件）
#   POST /api/v1/assistant/chat     非流式（脚本化验证用）：{answer, model, latency_s, usage}
#
# ★ 与上面的 /api/v1/ask* 养护管线**完全独立**：不检索、不取数、不注入、不做意图路由；
#   **不回退本地模型**（本地 qwen3 太弱），未配置 Key 时在**建立流之前**就返回可读错误。
#   金额不由模型编：系统提示（assistant.SYSTEM_PROMPT）已要求价格/工期只能给区间并注明
#   "仅供参考、需现场核实"，不得给出精确到元的确定金额。
# ============================================================

class AssistantRequest(BaseModel):
    query: str
    history: list = []          # [{role: user|assistant, content}] 既往对话（可选，仅取最近 10 条）
    system_prompt: str = ""     # 覆盖默认系统提示（可选，留空用 assistant.SYSTEM_PROMPT）


@app.post("/api/v1/assistant/stream")
def assistant_stream(req: AssistantRequest):
    """SSE 流式通用问答（DeepSeek 直连）。

    事件序列：`token`（增量文本，多次）→ `done`（answer/model/latency_s/first_token_ms/tokens/usage）；
    失败只发 `error` 事件（可读文案），**不抛裸异常、不 500**。
    未配置 CODER_API_KEY → **建流之前**返回 400 + 可读 detail（前端显示错误态而非 network error）。
    心跳：与 ask_stream 一致，每 15s 一个 `: ping` 注释帧，避免长回答被网关掐断。
    """
    import queue as _queue
    import threading as _threading

    if not assistant.is_ready():
        raise HTTPException(status_code=400, detail=assistant.unavailable_message())

    def event_stream():
        q: "_queue.Queue" = _queue.Queue()

        def _worker():
            try:
                for ev in assistant.stream(req.query, req.history):
                    q.put(_sse(ev))
            except Exception as exc:  # noqa: BLE001 —— 兜底转可读事件，绝不 500
                import logging
                logging.getLogger("app.assistant").warning("assistant/stream 异常：%s", exc)
                q.put(_sse({"event": "error", "data": {
                    "message": f"服务内部错误：{type(exc).__name__}: {exc}".replace("\n", " ")[:300],
                    "code": "internal"}}))
            finally:
                q.put(None)

        _threading.Thread(target=_worker, daemon=True).start()
        while True:
            try:
                item = q.get(timeout=15)
            except _queue.Empty:
                yield ": ping\n\n"
                continue
            if item is None:
                break
            yield item

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/v1/assistant/chat")
def assistant_chat(req: AssistantRequest):
    """非流式通用问答（便于脚本化验证）：{answer, model, latency_s, usage}
    失败 → 400（Key/入参问题）或 502（上游失败）+ 可读 detail，同样不抛裸 500。"""
    res = assistant.chat(req.query, req.history)
    if not res.get("ok"):
        code = res.get("code") or "api_error"
        status = 400 if code in ("no_api_key", "empty_query") else 502
        raise HTTPException(status_code=status, detail=res.get("error") or "云端问答失败")
    return {
        "answer": res["answer"],
        "model": res["model"],
        "latency_s": res["latency_s"],
        "usage": res.get("usage") or {},
        "finish_reason": res.get("finish_reason", ""),
        "provider": "deepseek",
        "fallback": False,
        "history_items": res.get("history_items", 0),
    }


@app.post("/api/v1/auth/register")
def register(req: RegisterRequest):
    """租户注册：写元数据 + 自动创建向量集合 collection_tenant_{code}"""
    try:
        tenant = db.create_tenant(req.name, req.code)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # 自动创建向量集合
    client = retrieval.get_client()
    collection = f"collection_tenant_{tenant['code']}"
    retrieval.ensure_collection(client, collection)
    return {"tenant": tenant, "collection": collection, "status": "created"}


@app.get("/api/v1/auth/tenants")
def tenants():
    """租户列表"""
    return db.list_tenants()


@app.put("/api/v1/auth/tenants/{tenant_id}")
def update_tenant(tenant_id: int, req: UpdateTenantRequest):
    """改租户名称"""
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="租户名称不能为空")
    updated = db.update_tenant(tenant_id, name)
    if not updated:
        raise HTTPException(status_code=404, detail="租户不存在")
    return {"tenant": updated, "status": "updated"}


@app.delete("/api/v1/auth/tenants/{tenant_id}")
def delete_tenant(tenant_id: int):
    """删除租户：删元数据 + 删其 Qdrant 向量集合 + 删其细目清单"""
    removed = db.delete_tenant(tenant_id)
    if not removed:
        raise HTTPException(status_code=404, detail="租户不存在")
    # 清理向量集合（存在则删；不存在静默）
    try:
        client = retrieval.get_client()
        client.delete_collection(removed["collection"])
    except Exception:
        pass
    # 清理该租户的细目清单（避免遗留孤儿清单）
    try:
        lst = price_store.get_list_by_code(removed["code"])
        if lst:
            price_store.delete_list(lst["id"])
    except Exception:
        pass
    return {"deleted": removed, "status": "deleted"}


@app.get("/api/v1/knowledge/template")
def download_template():
    """下载 Excel 台账导入模板（静态资源，随代码发布）"""
    path = Path(__file__).resolve().parent / "static" / "templates" / "台账导入模板.xlsx"
    if not path.exists():
        raise HTTPException(status_code=404, detail="模板资源缺失，请检查部署包完整性（app/static/templates/）")
    return FileResponse(path, filename="台账导入模板.xlsx", media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/v1/knowledge/import")
async def import_ledger(tenant_id: int | str = 1, file: UploadFile = File(...)):
    """上传 Excel 台账（同步导入；数据量小时足够，量大再改异步）"""
    if not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx/.xls 文件")
    data = await file.read()
    result = import_excel.import_excel(data, tenant_id, file.filename)
    task_id = str(uuid.uuid4())[:8]
    _import_tasks[task_id] = {**result, "status": "success", "created_at": time.time()}
    return {"task_id": task_id, **result}


@app.get("/api/v1/knowledge/import/{task_id}")
def import_status(task_id: str):
    task = _import_tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@app.get("/api/v1/knowledge/collections")
def list_collections():
    """列出向量库所有集合（调试用）"""
    client = retrieval.get_client()
    return [c.name for c in client.get_collections().collections]


@app.get("/api/v1/knowledge/points")
def list_points(collection: str, limit: int = 200, keyword: str = ""):
    """列出指定集合的数据点（供数据浏览页）。keyword 非空时服务端按正文/分类模糊过滤后再返回。"""
    client = retrieval.get_client()
    if collection not in [c.name for c in client.get_collections().collections]:
        raise HTTPException(status_code=404, detail=f"集合不存在: {collection}")
    kw = keyword.strip().lower()
    points, offset, out = [], None, []
    while True:
        batch, offset = client.scroll(
            collection_name=collection, limit=min(limit, 200), offset=offset,
            with_payload=True, with_vectors=False,
        )
        for p in batch:
            pl = p.payload or {}
            text = str(pl.get("text") or "")
            cat = str(pl.get("category") or pl.get("source") or "")
            if kw and kw not in text.lower() and kw not in cat.lower():
                continue
            out.append({"id": str(p.id), "score": None, "payload": pl})
        if offset is None or len(out) >= limit:
            break
    info = client.get_collection(collection)
    return {"collection": collection, "count": len(out), "points": out[:limit]}


class SegmentRequest(BaseModel):
    """路网路段技术状况数据输入"""
    seg_id: str
    road_class: str          # 高速/一级/二级/三级/四级
    road_type: str           # 沥青/水泥
    length_km: float
    pci: float
    rqi: float | None = None
    rdi: float | None = None
    sri: float | None = None
    disease: str = ""
    remark: str = ""


@app.post("/api/v1/planning/analyze")
def planning_analyze(segments: list[SegmentRequest], unit_cost: float = 50.0):
    """养护需求分析：输入路网数据 → 输出养护需求清单（规范5.6）"""
    segs = [
        planning.RoadSegment(**s.model_dump())
        for s in segments
    ]
    needs = planning.analyze_network(segs, unit_cost=unit_cost)
    # 汇总统计
    summary = {}
    for n in needs:
        summary[n.need_type] = summary.get(n.need_type, 0) + 1
    return {
        "total": len(needs),
        "summary": summary,
        "needs": [n.__dict__ for n in needs],
    }


@app.post("/api/v1/planning/projects")
def planning_projects(needs: list[dict], plan_years: int = 3, year_start: int = 2027):
    """需求清单 → 养护工程项目库（规范6.3/附录D排序）"""
    need_items = [planning.NeedItem(**n) for n in needs]
    projects = planning.build_project_library(need_items, plan_years=plan_years, year_start=year_start)
    return {"total": len(projects), "projects": [p.__dict__ for p in projects]}


@app.get("/api/v1/knowledge/price-items")
def price_items(keyword: str = "", chapter: str = "", tenant_id: str | None = None,
                list_id: int | None = None):
    """细目清单查询（兼容旧接口 + 支持租户维度）：
    - 无参：返回公共清单（与改造前一致）
    - tenant_id：返回该租户的合同清单；该租户未配置清单时自动回退公共清单
    - list_id：直接按清单 id 查询
    """
    return price_store.tree_for(tenant_code=tenant_id, list_id=list_id,
                                keyword=keyword, chapter=chapter)


def _filter_price_items(items, keyword):
    """递归过滤细目，保留含关键词的节点及其祖先链"""
    if not keyword:
        return items
    out = []
    for it in items:
        hit_self = keyword in it.get("no", "") or keyword in it.get("name", "")
        child_hits = _filter_price_items(it.get("children", []), keyword)
        if hit_self or child_hits:
            out.append({**it, "children": child_hits})
    return out


def _count_price_items(items):
    n = len(items)
    for it in items:
        n += _count_price_items(it.get("children", []))
    return n


# ============================================================
# 细目清单管理（价格库）：公共清单 + 各租户清单，增删改查 / Excel 导入导出
# ============================================================

class PriceListCreateRequest(BaseModel):
    tenant_code: str | None = None
    tenant_id: int | str | None = None
    name: str = ""
    copy_from: str | None = None   # "public"=从公共清单复制初值；或源清单 id


class PriceItemCreateRequest(BaseModel):
    list_id: int
    item_no: str
    item_name: str
    unit: str = ""
    price: float | None = None
    chapter_no: str = ""
    chapter_name: str = ""
    chapter_code: str = ""
    parent_no: str = ""
    sort_order: int | None = None


class PriceItemUpdateRequest(BaseModel):
    item_no: str | None = None
    item_name: str | None = None
    unit: str | None = None
    price: float | None = None
    chapter_no: str | None = None
    chapter_name: str | None = None
    chapter_code: str | None = None
    parent_no: str | None = None
    sort_order: int | None = None
    status: int | None = None


def _resolve_tenant_code(tenant_code: str | None, tenant_id) -> str:
    code = tenant_code
    if not code and tenant_id is not None:
        t = db.get_tenant(tenant_id)
        code = t["code"] if t else str(tenant_id)
    if not code:
        raise HTTPException(status_code=400, detail="缺少 tenant_code / tenant_id")
    return code


@app.get("/api/v1/price-lists")
def price_lists():
    """全部细目清单（公共 + 各租户）及条数统计"""
    return {"lists": price_store.list_lists(), "public_code": price_store.PUBLIC_CODE}


@app.post("/api/v1/price-lists")
def price_list_create(req: PriceListCreateRequest):
    """为租户新建清单（copy_from='public' 时可从公共清单复制一份作为初值）"""
    code = _resolve_tenant_code(req.tenant_code, req.tenant_id)
    t = db.get_tenant(code)
    try:
        return price_store.create_list(code, name=req.name, tenant_id=(t["id"] if t else None),
                                       copy_from=req.copy_from)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/v1/price-lists/{list_id}")
def price_list_delete(list_id: int):
    """删除租户清单（公共清单不可删）"""
    try:
        return price_store.delete_list(list_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/price-lists/{list_id}/items")
def price_list_items(list_id: int, keyword: str = "", chapter: str = ""):
    """按清单 id 查看细目（树形 + 统计）"""
    data = price_store.tree_for(list_id=list_id, keyword=keyword, chapter=chapter)
    if not data.get("list"):
        raise HTTPException(status_code=404, detail="清单不存在")
    return data


@app.get("/api/v1/price-items/source")
def price_items_source(tenant_id: str):
    """某租户实际生效的取价清单（用于前端提示：本租户清单 / 回退公共清单）"""
    tenant_code = _resolve_tenant_code(None, tenant_id)
    lst = price_store.get_list_by_code(tenant_code)
    pub = price_store.get_list_by_code(price_store.PUBLIC_CODE)
    return {
        "tenant_code": tenant_code,
        "has_tenant_list": bool(lst),
        "list": price_store._list_brief(lst) if lst else None,
        "public": price_store._list_brief(pub) if pub else None,
        "fallback_public": not bool(lst),
    }


@app.post("/api/v1/price-items")
def price_item_create(req: PriceItemCreateRequest):
    """新增细目"""
    try:
        return price_store.create_item(req.list_id, req.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/v1/price-items/{item_id}")
def price_item_update(item_id: int, req: PriceItemUpdateRequest):
    """修改细目（局部更新：只传需要改的字段）"""
    try:
        return price_store.update_item(item_id, req.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/v1/price-items/{item_id}")
def price_item_delete(item_id: int):
    """删除细目（连带其子级）"""
    try:
        return price_store.delete_item(item_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/price-items/template")
def price_items_template():
    """下载细目清单导入模板（xlsx）"""
    data = price_store.template_bytes()
    return StreamingResponse(
        BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=price_items_template.xlsx"},
    )


@app.get("/api/v1/price-items/export")
def price_items_export(list_id: int):
    """导出清单数据（xlsx，与模板同列）"""
    try:
        data, fname = price_store.export_xlsx(list_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"导出失败：{e}")
    return StreamingResponse(
        BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=price_items_{list_id}.xlsx"},
    )


@app.post("/api/v1/price-items/import/preview")
async def price_items_import_preview(list_id: int, mode: str = "merge", file: UploadFile = File(...)):
    """导入预览（不写库）：返回会新增/覆盖/无价各多少条、哪些单价会变化、哪些行有问题"""
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 文件（请用下载的模板填写）")
    raw = await file.read()
    result = price_store.preview_import(raw, list_id, mode=mode)
    if result.get("errors") and not result.get("total"):
        raise HTTPException(status_code=400, detail="；".join(result["errors"][:3]))
    return result


class BatchPriceRequest(BaseModel):
    ids: list[int]
    op: str = "set"          # set=统一价 / percent=按比例±% / delta=按金额±元
    value: float = 0.0


class BatchDeleteRequest(BaseModel):
    ids: list[int]


@app.post("/api/v1/price-items/batch-update")
def price_items_batch_update(req: BatchPriceRequest):
    """批量改价（勾选多行后统一价 / 按比例调整 / 加减金额）"""
    try:
        return price_store.batch_update_prices(req.ids, op=req.op, value=req.value)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/price-items/batch-delete")
def price_items_batch_delete(req: BatchDeleteRequest):
    """批量删除细目（各自连带子级）"""
    return price_store.batch_delete_items(req.ids)


@app.post("/api/v1/price-items/import")
async def price_items_import(list_id: int, mode: str = "merge", file: UploadFile = File(...)):
    """Excel 导入细目（mode=merge 按编号幂等覆盖；mode=replace 先清空再写入）"""
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 文件（请用下载的模板填写）")
    raw = await file.read()
    result = price_store.import_excel(raw, list_id, mode=mode, source_file=file.filename)
    if result.get("errors") and result.get("success_rows") == 0:
        raise HTTPException(status_code=400, detail="；".join(result["errors"][:3]))
    return result


@app.post("/api/v1/price-items/seed-public")
def price_items_seed_public(force: bool = False):
    """把 data/price_list.json 同步为公共清单（force=true 覆盖重建）"""
    return price_store.seed_public_from_json(force=force)


@app.get("/api/v1/bvr/ping")
def bvr_ping():
    """外部 BVR 业务库连接自检（只读）。未配置 BVR_DB_URL 时返回 connected=false"""
    from app.services import bvr
    return bvr.ping()


@app.get("/api/v1/bvr/tables")
def bvr_tables(limit: int = 100, only_with_data: bool = True):
    """外部 BVR 库表清单（只读，供对接选表）"""
    from app.services import bvr
    if not bvr.enabled():
        raise HTTPException(status_code=400, detail="未配置 BVR_DB_URL（外部 BVR 库未接入）")
    try:
        return {"tables": bvr.tables(limit=limit, only_with_data=only_with_data)}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"查询失败：{type(e).__name__}: {e}")


@app.get("/api/v1/bvr/type-map")
def bvr_type_map(only_confirmed: bool = False):
    """BVR 风险类型 → 病种/细目 映射字典（B 方案：带置信度，可人工确认；改表即生效）"""
    from app.services import patrol_store
    return {"items": patrol_store.list_type_map(only_confirmed=only_confirmed)}


@app.get("/api/v1/bvr/dict")
def bvr_dict(dict_type: str = "dispose_type"):
    """BVR 字典（如 dispose_type：0 日常保洁 / 1 日常养护 / 3 暂不处置 / 4 无需处置）"""
    from app.services import patrol_store
    return {"dict_type": dict_type, "items": patrol_store.get_dict(dict_type)}


@app.get("/api/v1/patrol/overview")
def patrol_overview(tenant_code: str):
    """巡查数据看板概览（严格按租户隔离）"""
    from app.services import patrol_store
    return patrol_store.overview(tenant_code)


@app.get("/api/v1/patrol/risk-points")
def patrol_risk_points(tenant_code: str, road: str = "", level: int | None = None,
                       risk_type: str = "", dispose: str = "", keyword: str = "",
                       limit: int = 200, offset: int = 0):
    """巡查病害明细（列表与地图共用）"""
    from app.services import patrol_store
    return patrol_store.risk_points(tenant_code, road=road, level=level, risk_type=risk_type,
                                    dispose=dispose, keyword=keyword, limit=limit, offset=offset)


@app.get("/api/v1/patrol/daily")
def patrol_daily(tenant_code: str, days: int = 60):
    """风险趋势（按日）"""
    from app.services import patrol_store
    return {"tenant_code": tenant_code, "items": patrol_store.daily_trend(tenant_code, days=days)}


@app.get("/api/v1/patrol/tasks")
def patrol_tasks(tenant_code: str, limit: int = 200):
    """巡查任务"""
    from app.services import patrol_store
    return {"tenant_code": tenant_code, "items": patrol_store.tasks(tenant_code, limit=limit)}


@app.get("/api/v1/patrol/pothole")
def patrol_pothole(tenant_code: str):
    """坑槽日报汇总（含待修面积与按本租户/公共单价的预估金额）"""
    from app.services import patrol_store
    return {"tenant_code": tenant_code, "items": patrol_store.pothole_daily(tenant_code)}


class PatrolAskRequest(BaseModel):
    tenant_code: str
    risk_id: str
    qty: float | None = None
    unit: str = ""
    road_type: str = "沥青"
    mode: str = "fast"
    provider: str = "local"


class PatrolCaseRebuildRequest(BaseModel):
    tenant_code: str
    dedup: bool = True
    with_rule_cases: bool = True
    limit: int | None = None
    only_maintained: bool = True   # False：该租户无处置字段时，用全部路面病害记录建案


class PatrolPriceListRequest(BaseModel):
    tenant_code: str
    name: str = ""
    copy_from_public: bool = True


@app.post("/api/v1/bvr/ask")
def bvr_ask(req: PatrolAskRequest):
    """巡查病害一键问诊：取病害 → 拼提问 → 调问答内核 → 回显映射 + 留痕（合规：默认本地模型）"""
    from app.services import patrol_ask
    try:
        return patrol_ask.ask_risk(req.tenant_code, req.risk_id, qty=req.qty, unit=req.unit,
                                   road_type=req.road_type, mode=req.mode, provider=req.provider)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"问诊失败：{type(e).__name__}: {e}")


@app.post("/api/v1/patrol/cases/rebuild")
def patrol_cases_rebuild(req: PatrolCaseRebuildRequest):
    """重建租户案例库（巡查记录 → 案例 → 向量化入库；幂等）"""
    from app.services import patrol_ask
    try:
        return patrol_ask.upsert_cases(req.tenant_code, dedup=req.dedup,
                                       with_rule_cases=req.with_rule_cases, limit=req.limit,
                                       only_maintained=req.only_maintained)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"建库失败：{type(e).__name__}: {e}")


@app.delete("/api/v1/patrol/cases")
def patrol_cases_purge(tenant_code: str):
    """清空本模块写入的租户案例（按 source 过滤，仅动该租户集合）"""
    from app.services import patrol_ask
    return patrol_ask.purge_cases(tenant_code)


@app.post("/api/v1/patrol/price-list")
def patrol_price_list(req: PatrolPriceListRequest):
    """为租户建细目清单（默认从公共清单复制），使金额来源标注为本租户合同清单"""
    from app.services import patrol_ask
    try:
        return patrol_ask.create_price_list(req.tenant_code, name=req.name,
                                            copy_from_public=req.copy_from_public)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/patrol/type-map/coverage")
def patrol_type_coverage(tenant_code: str):
    """类型映射覆盖率（按来源：AI 项 / vc_code / 未映射）"""
    from app.services import patrol_store
    return patrol_store.type_map_coverage(tenant_code)


@app.get("/api/v1/patrol/categories")
def patrol_categories(tenant_code: str):
    """病害类别汇总（路面病害 / 交安设施 / 路面污染 …）"""
    from app.services import patrol_store
    return {"tenant_code": tenant_code, "items": patrol_store.category_summary(tenant_code)}


@app.get("/admin")
def admin_page():
    """数据浏览页（租户 + 向量集合内容）"""
    html = (Path(__file__).resolve().parent.parent / "app" / "static" / "admin.html")
    if html.exists():
        return FileResponse(html)
    raise HTTPException(status_code=404, detail="admin.html 未生成")


# ============================================================
# 编码专家（代码编辑模型，增量；未配置 Key 时仅 meta 返回 ready=false）
# ============================================================

from app import config  # noqa: E402
from app.services import coder  # noqa: E402


class CoderChatRequest(BaseModel):
    user_prompt: str
    sources: list = []          # [{type: tenant|collection|price_items|tenants, tenant_id?|collection?}]
    history: list = []          # [{role: user|assistant, content}] 既往对话（可选）
    current_html: str = ""      # 上一版页面（迭代修改时传入）


@app.get("/api/v1/coder/meta")
def coder_meta():
    """编码专家：可用数据源清单与启停状态"""
    tenants = db.list_tenants()
    srcs = [{"type": "tenant", "tenant_id": t["code"], "label": t["name"]} for t in tenants]
    srcs += [{"type": "collection", "collection": c, "label": n} for c, n in coder.SPEC_COLLECTIONS]
    srcs += [{"type": "risk_stats", "label": "巡检风险统计（bvr_t_risk）"},
             {"type": "risk_points", "label": "巡检风险明细抽样"},
             {"type": "price_items", "label": "细目清单标准价"},
             {"type": "tenants", "label": "全部租户列表"}]
    return {
        "ready": coder.is_ready(),
        "model": config.CODER_MODEL if coder.is_ready() else "",
        "sources": srcs,
    }


@app.post("/api/v1/coder/chat")
def coder_chat(req: CoderChatRequest):
    """对话生成/修改 HTML 页面（调用 DeepSeek deepseek-v4-flash）"""
    msgs = [{"role": m.get("role", "user"), "content": m.get("content", "")} for m in req.history]
    msgs.append({"role": "user", "content": req.user_prompt})
    return coder.chat(msgs, req.sources, current_html=req.current_html)


@app.post("/api/v1/coder/chat/stream")
def coder_chat_stream(req: CoderChatRequest):
    """SSE 流式生成：meta → token… → done（前端展示生成过程）"""
    def event_stream():
        msgs = [{"role": m.get("role", "user"), "content": m.get("content", "")} for m in req.history]
        msgs.append({"role": "user", "content": req.user_prompt})
        for ev in coder.chat_stream(msgs, req.sources, current_html=req.current_html):
            data = json.dumps(ev["data"], ensure_ascii=False)
            yield f"event: {ev['event']}\ndata: {data}\n\n"
    return StreamingResponse(event_stream(), media_type="text/event-stream")


class CoderExportRequest(BaseModel):
    html: str
    sources: list = []
    fmt: str = "snapshot"   # snapshot=离线快照 .html；word=.doc 包装


@app.post("/api/v1/coder/export")
def coder_export(req: CoderExportRequest):
    """导出：离线快照版 html（数据内联，双击即用）或 Word 兼容 .doc"""
    if req.fmt == "word":
        return coder.build_word(req.html, req.sources)
    return coder.build_snapshot(req.html, req.sources)


# ============================================================
# 巡检风险只读统计（供编码专家页面/统计页；表 bvr_t_risk）
# ============================================================

from app.services import risk_stats  # noqa: E402


@app.get("/api/v1/risk/stats")
def risk_stats_overview():
    """巡检风险聚合统计：总量/等级/路段/机构/城市/趋势"""
    return risk_stats.stats()


@app.get("/api/v1/risk/points")
def risk_points(level: int | None = None, limit: int = 200):
    """巡检风险明细抽样（只读）"""
    return {"total_filtered": None, "points": risk_stats.points(level=level, limit=limit)}

# ============================================================
# 病害成因分析（Cause Analysis）· 见 docs/成因分析-实施方案.md
#   GET  /api/v1/cause/segments   列出可分析路段（按病害点数）
#   POST /api/v1/cause/analyze    单路段分析（区域判定 + 程序特征 + LLM 结构化归因 + 程序注入可视化）
#                                 传 risk_id 则为**单条病害**口径（该点位 + 所属桩号区段上下文）
#   POST /api/v1/cause/batch      批量分析（后台线程 + 任务查询）
#   GET  /api/v1/cause/batch/{task_id}
#   GET  /api/v1/cause/results    历史结果列表
#   GET  /api/v1/cause/result     单条完整结果（含十段自然语言）
#   GET  /api/v1/cause/packs      已加载的补充包 + 内核纯净度自检     ← v3 P0
#   GET  /api/v1/cause/region     区域判定预览（第零步，不调 LLM）    ← v3 P0
#   POST /api/v1/cause/pack-bind  租户 ↔ 补充包绑定/解绑              ← v3 P0
# ============================================================
_cause_tasks: dict = {}


def _require_tenant(tenant_code: str) -> None:
    """租户必须存在：未知租户直接 400（**不再为它自动创建空集合**，避免被刷垃圾集合）"""
    from app import db as _db
    if not _db.get_tenant(tenant_code):
        raise HTTPException(
            status_code=400,
            detail=f"租户不存在：{tenant_code}（不会为未知租户创建向量集合；"
                   f"可用 GET /api/v1/auth/tenants 查询现有租户）")


class CauseAnalyzeRequest(BaseModel):
    tenant_code: str
    segment_id: str = ""          # 形如 "S20|S20_K224"；也可用 road_name + stake 指定
    road_name: str = ""
    stake: str = ""
    risk_id: str = ""              # 第 2 条：单条病害模式（传了就按"该点位 + 所属区段上下文"分析）
    provider: str = "deepseek"     # deepseek（推荐）| local（兜底，慢约 18 倍）
    save: bool = True


class CauseBatchRequest(BaseModel):
    tenant_code: str
    limit: int = 3                 # 单批最多 3 个路段（防止一次跑爆）
    min_points: int = 30
    provider: str = "deepseek"
    save: bool = True


@app.get("/api/v1/cause/segments")
def cause_segments(tenant_code: str, min_points: int = 30, limit: int = 50):
    """列出可分析路段（按路面病害点数排序；已排除交安设施等范围外点位）"""
    _require_tenant(tenant_code)
    from app.services import cause_features as cf
    pts = cf.load_points(tenant_code)
    segs = cf.aggregate_segments(pts, min_points=min_points)
    return {
        "tenant_code": tenant_code,
        "total_points": len(pts),
        "segments": segs[:max(1, limit)],
        "total_segments": len(segs),
        "note": "分析单元=(道路, 桩号区段)；已按 cause_dict 过滤非路面病害",
    }


def _cause_run(tenant_code: str, segment: dict, provider: str, save: bool,
               target_point: dict | None = None) -> dict:
    from app.services import cause_analysis as ca
    from app.services import cause_features as cf
    feat = cf.build_features(tenant_code, segment, target_point=target_point)
    payload = ca.analyze(feat, provider=provider, save=save)
    try:
        feats = cf.digest(feat)          # 程序算的指标摘要（前端展示，可核验）
    except Exception:
        feats = {}
    return {"segment_id": feat["segment_id"], "payload": payload, "features": feats,
            "analysis_unit": feat.get("analysis_unit") or {}}


@app.post("/api/v1/cause/analyze")
def cause_analyze(req: CauseAnalyzeRequest):
    """单路段/单条病害成因分析：程序算全部指标 → LLM 只做归因表述（严格 JSON + 校验重试）。

    传了 `risk_id`（第 2 条）时走**单点模式**：特征集 = 该点位 + 其所属桩号区段（作为上下文），
    仍走同一套内核与补充包；结果落库的 segment_id 用 `道路|桩号|risk:<risk_id>`，
    与区段级结果**互不覆盖**。risk_id 必须属于本租户，跨租户传入一律 404（不读别的租户的病害）。
    """
    from app.services import cause_features as cf
    from app.services import cause_store as cs

    cs.ensure_schema()
    _require_tenant(req.tenant_code)
    pts = cf.load_points(req.tenant_code)

    if req.risk_id:                      # ---- 单点模式 ----
        try:
            seg, target = cf.build_risk_segment(req.tenant_code, req.risk_id, points=pts)
        except LookupError as e:
            # 不存在 / 不属于本租户 / 非路面病害：一律 404（不泄露"该 risk_id 在别处存在"）
            raise HTTPException(status_code=404, detail=str(e))
        try:
            return _cause_run(req.tenant_code, seg, req.provider, req.save, target_point=target)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"成因分析失败：{type(e).__name__}: {e}")

    segs = cf.aggregate_segments(pts, min_points=1)
    seg = None
    if req.segment_id:
        seg = next((s for s in segs if s["segment_id"] == req.segment_id), None)
    if seg is None and req.road_name and req.stake:
        seg = next((s for s in segs
                    if s["road_name"] == req.road_name and s["stake"] == req.stake), None)
    if seg is None:
        raise HTTPException(status_code=404, detail=f"未找到路段：{req.segment_id or (req.road_name + '|' + req.stake)}")
    try:
        return _cause_run(req.tenant_code, seg, req.provider, req.save)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"成因分析失败：{type(e).__name__}: {e}")


def _cause_batch_worker(task_id: str) -> None:
    """批量后台执行：**任务落库、按 cursor 断点续跑**（进程重启后可用 /resume 继续）"""
    from app.services import cause_features as cf
    from app.services import cause_store as cs
    t = cs.get_task(task_id) or {}
    tenant = t.get("tenant_code", "")
    provider = t.get("provider", "deepseek")
    min_points = int(t.get("min_points") or 30)
    limit_n = int(t.get("limit_n") or 0)
    items = list(t.get("items") or [])
    cursor = int(t.get("cursor") or 0)
    try:
        pts = cf.load_points(tenant)
        segs = cf.aggregate_segments(pts, min_points=min_points)
        if limit_n > 0:
            segs = segs[:limit_n]
        cs.update_task(task_id, status="running", error="")
        for i in range(cursor, len(segs)):
            s = segs[i]
            try:
                r = _cause_run(tenant, s, provider, True)
                hyps = r["payload"].get("cause_hypotheses") or [{}]
                m = r["payload"].get("_meta") or {}
                items.append({
                    "segment_id": r["segment_id"],
                    "top_cause": (hyps[0] or {}).get("cause"),
                    "top_confidence": (hyps[0] or {}).get("confidence"),
                    "provider": m.get("provider"), "degraded": m.get("degraded"),
                })
                cs.update_task(task_id, done=len(items), cursor=i + 1,
                               items=json.dumps(items, ensure_ascii=False))
            except Exception as e:  # noqa: BLE001 —— 单段失败不中断整批
                items.append({"segment_id": s["segment_id"], "error": f"{type(e).__name__}: {e}"})
                cs.update_task(task_id, failed=int(t.get("failed") or 0) + 1, cursor=i + 1,
                               items=json.dumps(items, ensure_ascii=False))
        cs.update_task(task_id, status="success", done=len(items), cursor=len(segs))
    except Exception as e:  # noqa: BLE001
        cs.update_task(task_id, status="failed", error=f"{type(e).__name__}: {e}")


@app.post("/api/v1/cause/batch")
def cause_batch(req: CauseBatchRequest):
    """批量分析（后台线程 + **任务落库**；limit=0 表示全量，deepseek 约 19s/段）

    断点续跑：POST /api/v1/cause/batch/{task_id}/resume 从上次 cursor 继续（进程重启后仍可用）。
    """
    import threading

    from app.services import cause_features as cf
    from app.services import cause_store as cs

    cs.ensure_schema()
    _require_tenant(req.tenant_code)
    task_id = str(uuid.uuid4())[:8]
    pts = cf.load_points(req.tenant_code)
    segs = cf.aggregate_segments(pts, min_points=req.min_points)
    limit_n = int(req.limit or 0)
    total = len(segs) if limit_n <= 0 else min(limit_n, len(segs))
    cs.create_task(task_id, req.tenant_code, total, limit_n, req.min_points, req.provider)
    threading.Thread(target=_cause_batch_worker, args=(task_id,), daemon=True).start()
    return {"task_id": task_id, "status": "running", "total": total,
            "note": "limit=0 为全量；可用 GET /api/v1/cause/batch/{task_id} 查进度，/resume 续跑"}


@app.get("/api/v1/cause/batch/{task_id}")
def cause_batch_status(task_id: str):
    """任务进度（落库，重启不丢）"""
    from app.services import cause_store as cs
    t = cs.get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    return t


@app.post("/api/v1/cause/batch/{task_id}/resume")
def cause_batch_resume(task_id: str):
    """断点续跑：从 cursor 继续未完成的路段"""
    import threading

    from app.services import cause_store as cs
    t = cs.get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    if t.get("status") == "running":
        return t | {"note": "任务仍在运行，无需续跑"}
    cs.update_task(task_id, status="running", error="")
    threading.Thread(target=_cause_batch_worker, args=(task_id,), daemon=True).start()
    return {"task_id": task_id, "status": "running", "cursor": t.get("cursor"),
            "done": t.get("done"), "total": t.get("total")}


@app.get("/api/v1/cause/tasks")
def cause_tasks(tenant_code: str = "", limit: int = 20):
    """批量任务列表（落库留痕）"""
    from app.services import cause_store as cs
    cs.ensure_schema()
    return {"tasks": cs.list_tasks(tenant_code or None, limit=max(1, min(limit, 100)))}


@app.get("/api/v1/cause/results")
def cause_results(tenant_code: str, limit: int = 50):
    """历史分析结果列表（留痕：含 provider / data_source / 置信度 / 时间）"""
    from app.services import cause_store as cs
    cs.ensure_schema()
    rows = cs.list_results(tenant_code, limit=max(1, min(limit, 200)))
    return {"tenant_code": tenant_code, "count": len(rows), "results": rows}


@app.get("/api/v1/cause/result")
def cause_result(tenant_code: str, segment_id: str = "", risk_id: str = ""):
    """单条完整结果（payload + 十段自然语言；取不到当前版本时回退最新一行）。

    · 原有区段查询行为不变：`segment_id=道路|桩号`。
    · 兼容第 2 条的**单点模式** id 形式 `道路|桩号|risk:<risk_id>`：可直接传该 id，
      也可传 `risk_id` + `road_name`/`stake`（服务端按唯一口径拼 id，避免前端各拼一套）。
    """
    from app.services import cause_features as cf
    from app.services import cause_store as cs
    if not segment_id and risk_id:
        try:
            pts = cf.load_points(tenant_code)
            seg, _t = cf.build_risk_segment(tenant_code, risk_id, points=pts)
        except LookupError:
            seg = None
        if seg is None:
            raise HTTPException(status_code=404,
                                detail=f"该租户下不存在病害点位 risk_id={risk_id}")
        segment_id = seg["segment_id"]
    if not segment_id:
        raise HTTPException(status_code=400, detail="请提供 segment_id 或 risk_id")
    r = cs.get_result(tenant_code, segment_id)
    if not r:
        raise HTTPException(status_code=404, detail="无该路段的分析结果，请先调用 /api/v1/cause/analyze")
    return r


# ------------------------------------------------------------
# 补充包与区域判定（v3 P0）：packs 清单 / 区域画像预览 / 租户绑定
#   GET  /api/v1/cause/packs        已加载的包 + 内核纯净度自检
#   GET  /api/v1/cause/region       某路段的区域判定结果（不调 LLM，秒回）
#   POST /api/v1/cause/pack-bind    租户 ↔ 补充包绑定/解绑（"加包不改代码"的落地入口）
# ------------------------------------------------------------

@app.get("/api/v1/cause/packs")
def cause_packs():
    """包清单（含搜索目录、内核版本、纯净度违例）"""
    from app.services import cause_pack as cp
    return cp.registry_summary()


class CausePackBindRequest(BaseModel):
    tenant_code: str
    pack_id: str
    action: str = "bind"          # bind | unbind
    priority: int = 100
    note: str = ""


@app.post("/api/v1/cause/pack-bind")
def cause_pack_bind(req: CausePackBindRequest):
    """租户绑定/解绑地区补充包（下次分析即生效；不需改任何代码）"""
    from app.services import cause_store as cs
    cs.ensure_schema()
    if req.action == "unbind":
        n = cs.unbind_pack(req.tenant_code, req.pack_id)
        return {"tenant_code": req.tenant_code, "pack_id": req.pack_id,
                "action": "unbind", "removed": n, "bindings": cs.list_bindings(req.tenant_code)}
    cs.bind_pack(req.tenant_code, req.pack_id, priority=req.priority, note=req.note)
    return {"tenant_code": req.tenant_code, "pack_id": req.pack_id,
            "action": "bind", "bindings": cs.list_bindings(req.tenant_code)}


@app.get("/api/v1/cause/region")
def cause_region_preview(tenant_code: str, segment_id: str = "", road_name: str = "", stake: str = ""):
    """区域判定预览（第零步）：程序算指标 → 判定气候区/叠加特征/范式，不调 LLM。"""
    from app.services import cause_features as cf
    from app.services import cause_pack as cp
    from app.services import cause_region as cr
    from app.services import cause_store as cs
    cs.ensure_schema()
    _require_tenant(tenant_code)
    pts = cf.load_points(tenant_code)
    segs = cf.aggregate_segments(pts, min_points=10)
    seg = next((s for s in segs if s["segment_id"] == segment_id), None)
    if seg is None and road_name and stake:
        seg = next((s for s in segs if s["road_name"] == road_name and s["stake"] == stake), None)
    if seg is None:
        raise HTTPException(status_code=404, detail="未找到该路段（可用 /api/v1/cause/segments 查询）")
    feat = cf.build_features(tenant_code, seg, points=pts)
    reg = cp.Registry()
    packs, rejected = cp.select(reg, {"climate_type": []}, cs.tenant_packs(tenant_code))
    merged = cp.merge(packs)
    region = cr.detect(feat.get("region_metrics") or {}, packs, merged,
                       data_availability=feat.get("data_availability"),
                       data_source=(feat.get("weather_context") or {}).get("data_source", "real"))
    region["packs_rejected"] = rejected
    return {"tenant_code": tenant_code, "segment_id": seg["segment_id"],
            "region_profile": region, "region_metrics": feat.get("region_metrics"),
            "data_availability": feat.get("data_availability"),
            "packs": [p.label() for p in packs]}


# ============================================================
# 卡塔尔养护决策大屏（cockpit）· 只读聚合 + 程序计算的指标 / 方案 / 曲线
#   GET /api/v1/cockpit/i18n                数据字段多语言词典（zh/en/ar；不传 lang 给三语全量）
#   GET /api/v1/cockpit/overview            顶部汇总（总病害/未修复/路段数/平均 PCI）
#   GET /api/v1/cockpit/segments            路段列表（名称/管理单位/长度/未修复数/PCI）
#   GET /api/v1/cockpit/segment             路段详情（桩号范围/单位/长度/严重程度分类/图片序列/PQI·PCI·RQI）
#   GET /api/v1/cockpit/diseases            病害落图（bbox / segment / status / level）
#   GET /api/v1/cockpit/disease             单点病害详情（全字段 + 所属路段上下文）
#   GET /api/v1/cockpit/segment/trend       历史病害 × 温度/降雨/交通量（按日）
#   GET /api/v1/cockpit/segment/plans       百米桩切分方案列表（字段仅 slice_id/plan_name/amount）
#   GET /api/v1/cockpit/slice               切分详情 + 未来 3 年 PQI/PCI 衰减
#   GET /api/v1/cockpit/disease/prediction  单点未来 1 年：不修复 / 经济型 / 性能型
#   GET /api/v1/cockpit/stake-curve         按桩号的病害数量曲线（每点带经纬度，供地图联动）
#   GET /api/v1/cockpit/heat                路段级热力（0~1，3D/2D 路网上色用）
#   ★ 金额 / 指标 / 曲线**全部由程序计算**（price.py + pavement_quality + decay + plan_catalog），
#     不经过 LLM；返回统一带 data_source（mock/derived）与 model_version。
#   ★ 多语言：上列端点（除 segment/trend 外）支持 `?lang=zh|en|ar`——不传 = 旧行为（逐字段不变）；
#     传了就本地化 `disease_name` / `level_name` 并保留原值到 `disease_name_zh` / `level_name_zh`，
#     顶层回显 `lang`。词表唯一权威在 app/services/i18n_dict.py。
# ============================================================
COCKPIT_DEFAULT_TENANT = "qa-demo"
COCKPIT_MODEL_VERSION = "cockpit-v1.0"


def _cockpit() -> object:
    from app.services import cockpit_store as ck
    return ck


def _cockpit_prepare(tenant_code: str):
    """租户校验 + 建表 + 取聚合索引（所有 cockpit 端点的统一前置）"""
    _require_tenant(tenant_code)
    ck = _cockpit()
    ck.ensure_schema()
    return ck


@app.get("/api/v1/cockpit/i18n")
def cockpit_i18n(lang: str = ""):
    """数据字段多语言词典（病害码 / 病种中文字面 / 严重等级 三语）。

    - `?lang=zh|en|ar` → 该语言单语视图（`codes` / `names` / `levels` + `meta`）；
    - 不传（或传非法值）→ **三语全量视图**，用于审计"哪些码、多少条、覆盖了哪些中文字面"。

    词典是**租户无关**的公共受控词表（病害码 ↔ 中文名的唯一权威是 `disease_map`），
    因此**不接 `tenant_code`、不做租户校验**——前端可在登录前/多租户切换时先取它。
    """
    from app.services import i18n_dict as _i18n
    return _i18n.dump(_i18n.normalize_lang(lang) or None)


@app.get("/api/v1/cockpit/overview")
def cockpit_overview(tenant_code: str = COCKPIT_DEFAULT_TENANT, refresh: int = 0,
                     lang: str = "", road_name: str = ""):
    """顶部汇总；`road_name` 非空时把口径收敛到该路（大屏默认只看所选路线）"""
    ck = _cockpit_prepare(tenant_code)
    out = ck.overview(tenant_code, refresh_quality=bool(refresh), road_name=road_name)
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/segments")
def cockpit_segments(tenant_code: str = COCKPIT_DEFAULT_TENANT, refresh: int = 0,
                     lang: str = "", road_name: str = ""):
    ck = _cockpit_prepare(tenant_code)
    out = ck.segments(tenant_code, refresh_quality=bool(refresh), road_name=road_name)
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/segment")
def cockpit_segment(tenant_code: str = COCKPIT_DEFAULT_TENANT, segment_id: str = "",
                    refresh: int = 0, lang: str = ""):
    """路段详情；segment_id 即道路名（同时兼容 road_name 传参）"""
    ck = _cockpit_prepare(tenant_code)
    seg_id = segment_id
    out = ck.segment_detail(tenant_code, seg_id, refresh_quality=bool(refresh))
    if out is None:
        opts = [s["segment_id"] for s in ck.segments(tenant_code)["segments"]]
        raise HTTPException(status_code=404,
                            detail=f"未找到路段：{seg_id}（可用 segment_id={opts}）")
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/diseases")
def cockpit_diseases(tenant_code: str = COCKPIT_DEFAULT_TENANT, segment_id: str = "",
                     bbox: str = "", status: str = "", level: int | None = None,
                     disease_code: str = "", limit: int = 2000, offset: int = 0,
                     lang: str = ""):
    """病害落图（轻量点）。bbox=`minLon,minLat,maxLon,maxLat`；status=pending|repaired"""
    ck = _cockpit_prepare(tenant_code)
    out = ck.diseases(tenant_code, segment_id=segment_id, bbox=bbox, status=status,
                      level=level, disease_code=disease_code, limit=limit, offset=offset)
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/disease")
def cockpit_disease(tenant_code: str = COCKPIT_DEFAULT_TENANT, risk_id: str = "",
                    lang: str = ""):
    ck = _cockpit_prepare(tenant_code)
    out = ck.disease_detail(tenant_code, risk_id)
    if out is None:
        raise HTTPException(status_code=404, detail=f"未找到病害点位：{risk_id}")
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/segment/trend")
def cockpit_segment_trend(tenant_code: str = COCKPIT_DEFAULT_TENANT, segment_id: str = "",
                          days: int = 365, end_day: str = ""):
    ck = _cockpit_prepare(tenant_code)
    out = ck.segment_trend(tenant_code, segment_id=segment_id, days=days, end_day=end_day)
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return out


@app.get("/api/v1/cockpit/segment/plans")
def cockpit_segment_plans(tenant_code: str = COCKPIT_DEFAULT_TENANT, segment_id: str = "",
                          plan_class: str = "economic", refresh: int = 0, lang: str = ""):
    """百米桩方案列表（轻量：**不传 lang 时**字段仅 slice_id / plan_name / amount）"""
    ck = _cockpit_prepare(tenant_code)
    out = ck.segment_plans(tenant_code, segment_id, plan_class=plan_class,
                           refresh_quality=bool(refresh), lang=lang)
    if out is None:
        raise HTTPException(status_code=404, detail=f"未找到路段：{segment_id}")
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/slice")
def cockpit_slice(tenant_code: str = COCKPIT_DEFAULT_TENANT, slice_id: str = "",
                  horizon_months: int = 36, lang: str = ""):
    """切分详情：桩号范围 + 病害统计 + 两档方案明细 + 未来 N 个月（默认 3 年）PQI/PCI 衰减"""
    ck = _cockpit_prepare(tenant_code)
    out = ck.slice_detail(tenant_code, slice_id, horizon_months=horizon_months)
    if out is None:
        raise HTTPException(status_code=404,
                            detail=f"未找到切片：{slice_id}（形如 `Doha Corniche#0003`，"
                                   f"可用 /api/v1/cockpit/segment/plans 取列表）")
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/disease/prediction")
def cockpit_disease_prediction(tenant_code: str = COCKPIT_DEFAULT_TENANT, risk_id: str = "",
                               months: int = 12, lang: str = ""):
    """单点未来 1 年：none / economic / performance 三组曲线（含 assumptions）"""
    ck = _cockpit_prepare(tenant_code)
    out = ck.disease_prediction(tenant_code, risk_id, months=months)
    if out is None:
        raise HTTPException(status_code=404, detail=f"未找到病害点位：{risk_id}")
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/stake-curve")
def cockpit_stake_curve(tenant_code: str = COCKPIT_DEFAULT_TENANT, segment_id: str = "",
                        lang: str = ""):
    ck = _cockpit_prepare(tenant_code)
    out = ck.stake_curve(tenant_code, segment_id=segment_id, lang=lang)
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/heat")
def cockpit_heat(tenant_code: str = COCKPIT_DEFAULT_TENANT, refresh: int = 0, lang: str = "",
                 road_name: str = ""):
    ck = _cockpit_prepare(tenant_code)
    out = ck.heat(tenant_code, refresh_quality=bool(refresh), lang=lang, road_name=road_name)
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/km-bands")
def cockpit_km_bands(tenant_code: str = COCKPIT_DEFAULT_TENANT, road_name: str = "",
                     date: str = "", lang: str = ""):
    """公里段路网层（2D 色带数据源）：最新评定月、方向去重后的公里段 + 实测 PCI/PQI/RQI。

    与 `/heat`（路段级热值）不同：这一层的粒度是**公里**，位置由该公里内病害点质心推出，
    色带按**实测 PCI 分档**上色（≥95 绿 / 85~95 黄 / <85 红）。
    """
    ck = _cockpit_prepare(tenant_code)
    out = ck.km_bands(tenant_code, road_name, assess_date=date)
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


@app.get("/api/v1/cockpit/km-band")
def cockpit_km_band(tenant_code: str = COCKPIT_DEFAULT_TENANT, road_name: str = "",
                    band: str = "", date: str = "", lang: str = ""):
    """单公里段详情：实测 PCI/PQI/RQI（逐条上下行记录）+ 段内病害构成 + 段内病害点列表"""
    ck = _cockpit_prepare(tenant_code)
    out = ck.km_band_detail(tenant_code, road_name, band=band, assess_date=date)
    if out is None:
        raise HTTPException(status_code=404,
                            detail=f"未找到公里段：{band}（road_name={road_name} 无公里段评定数据）")
    out["cockpit_model_version"] = COCKPIT_MODEL_VERSION
    return ck.localize(out, lang)


# ============================================================
# 卡塔尔养护决策大屏 · 阶段 7（`docs/卡塔尔大屏-API契约-阶段7.md`，16 个接口）
#   取数一律在 app/services/qa_store.py（只读 qa_* 表，三语走 qa_dict_i18n）
#   公共约定：tenant_code 必填（缺 → 422；未知 → 404）、lang 缺省 zh、列表 {total, items}
#   路径前缀 `/api/v1/qa/` 为新增，**不改动任何既有接口**。
# ============================================================
QA_DEFAULT_TENANT = "qa-demo"


def _qa():
    from app.services import qa_store as qa
    return qa


def _qa_prepare(tenant_code: str):
    """租户校验：未知租户 → **404**（契约通用约定；注意与既有 `_require_tenant` 的 400 不同）

    契约第 14 行明确"未知 `tenant_code` → 404"，而既有 `_require_tenant` 沿用 400，
    故本组接口用独立的前置校验，不动既有函数。
    """
    from app import db as _db
    if not _db.get_tenant(tenant_code):
        raise HTTPException(
            status_code=404,
            detail=f"租户不存在：{tenant_code}（可用 GET /api/v1/auth/tenants 查询现有租户）")
    return _qa()


def _qa_404(exc):
    """取数层 `QANotFound` → 404（未知工单号/方案码/设备码/病害号）"""
    raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/qa/road-condition")
def qa_road_condition(tenant_code: str, road_name: str = "", grade: str = "",
                      lang: str = "", limit: int = 50, offset: int = 0):
    """① 三套路况评估列表（病害数量 / 实测 PCI / LCMS 12 病种）+ 综合分与等级"""
    qa = _qa_prepare(tenant_code)
    return qa.road_condition(tenant_code, road_name=road_name, grade=grade, lang=lang,
                             limit=limit, offset=offset)


@app.get("/api/v1/qa/maintenance-history")
def qa_maintenance_history(tenant_code: str, road_name: str = "", order_type: str = "",
                           status: str = "", from_: str = Query("", alias="from"),
                           to: str = "", lang: str = "", limit: int = 50, offset: int = 0):
    """② 养护历史（病害修复 + 整体养护）；`from`/`to` 按计划日期 YYYY-MM-DD 过滤"""
    qa = _qa_prepare(tenant_code)
    return qa.maintenance_history(tenant_code, road_name=road_name, order_type=order_type,
                                  status=status, date_from=from_, date_to=to, lang=lang,
                                  limit=limit, offset=offset)


@app.get("/api/v1/qa/maintenance-order")
def qa_maintenance_order(tenant_code: str, order_no: str, lang: str = ""):
    """③ 单工单详情：流转 + 病害明细 + 造价 + 工具/器械/材料/人力四类资源"""
    qa = _qa_prepare(tenant_code)
    try:
        return qa.maintenance_order(tenant_code, order_no=order_no, lang=lang)
    except qa.QANotFound as e:
        _qa_404(e)


@app.get("/api/v1/qa/plan-resources")
def qa_plan_resources(tenant_code: str, plan_code: str, lang: str = ""):
    """④ 单方案资源投入（四类）+ 造价分类；`unit_cost = Σ(qty × unit_rate)`"""
    qa = _qa_prepare(tenant_code)
    try:
        return qa.plan_resources(tenant_code, plan_code=plan_code, lang=lang)
    except qa.QANotFound as e:
        _qa_404(e)


@app.get("/api/v1/qa/plan-cost")
def qa_plan_cost(tenant_code: str, disease_code: str = "", lang: str = ""):
    """⑤ 三型方案对比（经济型 / 性能型 / 长远型）"""
    qa = _qa_prepare(tenant_code)
    return qa.plan_cost(tenant_code, disease_code=disease_code, lang=lang)


@app.get("/api/v1/qa/facility/inventory")
def qa_facility_inventory(tenant_code: str, category: str = "", sub_category: str = "",
                          road_name: str = "", lang: str = "", limit: int = 50,
                          offset: int = 0):
    """⑥ 设施盘点（Ashghal 资产台账 1296 条）"""
    qa = _qa_prepare(tenant_code)
    return qa.facility_inventory(tenant_code, category=category,
                                 sub_category=sub_category, road_name=road_name, lang=lang,
                                 limit=limit, offset=offset)


@app.get("/api/v1/qa/facility/status")
def qa_facility_status(tenant_code: str, road_name: str = "", status: str = "",
                       device_type: str = "", lang: str = "", limit: int = 50,
                       offset: int = 0):
    """⑦ 设施状态监控（438 台设备；status_dist 恒含 normal/warning/fault/offline）"""
    qa = _qa_prepare(tenant_code)
    return qa.facility_status(tenant_code, road_name=road_name, status=status,
                              device_type=device_type, lang=lang, limit=limit, offset=offset)


@app.get("/api/v1/qa/facility/links")
def qa_facility_links(tenant_code: str, device_type: str = "", lang: str = ""):
    """⑧ 特殊设施数据链接集合（9 类设备；CCTV/PTZ 带 stream_url，车牌带最近 20 条）"""
    qa = _qa_prepare(tenant_code)
    return qa.facility_links(tenant_code, device_type=device_type, lang=lang)


@app.get("/api/v1/qa/facility/device")
def qa_facility_device(tenant_code: str, device_code: str, lang: str = ""):
    """⑨ 单设备台账 + 遥测序列 + 事件 + 车牌"""
    qa = _qa_prepare(tenant_code)
    try:
        return qa.facility_device(tenant_code, device_code=device_code, lang=lang)
    except qa.QANotFound as e:
        _qa_404(e)


@app.get("/api/v1/qa/cause/features")
def qa_cause_features(tenant_code: str, segment_code: str = "", road_name: str = "",
                      lang: str = "", limit: int = 50, offset: int = 0):
    """⑩ 成因 6 轴（雷达图数据源；axes 恒 6 条、顺序固定）"""
    qa = _qa_prepare(tenant_code)
    return qa.cause_features(tenant_code, segment_code=segment_code, road_name=road_name,
                             lang=lang, limit=limit, offset=offset)


@app.get("/api/v1/qa/cause/datasets")
def qa_cause_datasets(tenant_code: str, road_name: str = "", lang: str = ""):
    """⑪ 成因 6 类数据集概览（来源表 / 行数 / 时间窗 / 统计 / 样本）"""
    qa = _qa_prepare(tenant_code)
    return qa.cause_datasets(tenant_code, road_name=road_name, lang=lang)


@app.get("/api/v1/qa/predict")
def qa_predict(tenant_code: str, segment_code: str = "", road_name: str = "",
               lang: str = "", limit: int = 50, offset: int = 0):
    """⑫ 4 情景 × 37 月路况预测曲线（按段分页）"""
    qa = _qa_prepare(tenant_code)
    return qa.predict(tenant_code, segment_code=segment_code, road_name=road_name,
                      lang=lang, limit=limit, offset=offset)


@app.get("/api/v1/qa/predict/alerts")
def qa_predict_alerts(tenant_code: str, road_name: str = "", alert_level: str = "",
                      alert_type: str = "", lang: str = "", limit: int = 50,
                      offset: int = 0):
    """⑬ 预测预警清单（跌破阈值 / 快速劣化 + 推荐方案）"""
    qa = _qa_prepare(tenant_code)
    return qa.predict_alerts(tenant_code, road_name=road_name, alert_level=alert_level,
                             alert_type=alert_type, lang=lang, limit=limit, offset=offset)


@app.get("/api/v1/qa/disease-evolution")
def qa_disease_evolution(tenant_code: str, risk_id: str = "", road_name: str = "",
                         lang: str = "", limit: int = 50, offset: int = 0):
    """⑭ 未修复病害演化链（`risk_id` 给定但不存在 → 404）"""
    qa = _qa_prepare(tenant_code)
    try:
        return qa.disease_evolution(tenant_code, risk_id=risk_id, road_name=road_name,
                                    lang=lang, limit=limit, offset=offset)
    except qa.QANotFound as e:
        _qa_404(e)


@app.get("/api/v1/qa/road-segments")
def qa_road_segments(tenant_code: str, road_name: str = "", lang: str = "", limit: int = 2000):
    """⑮ 地球屏路网层：真几何（WGS84 `[经度, 纬度]`）+ 路况 + 分路汇总"""
    qa = _qa_prepare(tenant_code)
    return qa.road_segments(tenant_code, road_name=road_name, lang=lang, limit=limit)


@app.get("/api/v1/qa/facility/points")
def qa_facility_points(tenant_code: str, device_type: str = "", lang: str = "",
                       limit: int = 1000):
    """⑯ 地球屏设施/设备点层（438 台，含经纬度与状态）"""
    qa = _qa_prepare(tenant_code)
    return qa.facility_points(tenant_code, device_type=device_type, lang=lang, limit=limit)


# ============================================================
# 卡塔尔 **演示大屏**（独立路由 `/#/qatar`）· P2 的 8 个接口
#   需求：`docs/卡塔尔演示大屏-需求分析.md`
#   与上面 16 个"平台业务屏"接口并列、互不影响；取数同样只读 qa_* 表。
#   全部支持 `?lang=zh|en|ar`（缺省 zh），未知租户 → 404。
# ============================================================


@app.get("/api/v1/qa/dashboard")
def qa_dashboard(tenant_code: str, lang: str = ""):
    """⑰ 演示大屏首屏：stats 六卡 + 等级分布 + 按路汇总（一次请求拿全）"""
    qa = _qa_prepare(tenant_code)
    return qa.dashboard(tenant_code, lang=lang)


@app.get("/api/v1/qa/road-list")
def qa_road_list(tenant_code: str, granularity: str = "road",
                 road_name: str = "", lang: str = "", limit: int = 2000, offset: int = 0):
    """⑱ 路段列表：`granularity=road` 8 条路 / `=segment` 1,020 段（下钻用）"""
    qa = _qa_prepare(tenant_code)
    return qa.road_list(tenant_code, granularity=granularity, road_name=road_name,
                        lang=lang, limit=limit, offset=offset)


@app.get("/api/v1/qa/defect-detail")
def qa_defect_detail(tenant_code: str, risk_id: str, lang: str = ""):
    """⑲ 病害详情一屏：字段 + 图片轮播 + 成因雷达 + 置信度 + 文字成因 + 三型方案 + 演化"""
    qa = _qa_prepare(tenant_code)
    try:
        return qa.defect_detail(tenant_code, risk_id=risk_id, lang=lang)
    except qa.QANotFound as e:
        _qa_404(e)


@app.get("/api/v1/qa/segment-detail")
def qa_segment_detail(tenant_code: str, segment_code: str, lang: str = ""):
    """⑳ 路段详情一屏：三值(PQI/PCI/RQI) + 四套打分 + 严重度分布 + 轨迹轮播 + 百米桩方案"""
    qa = _qa_prepare(tenant_code)
    try:
        return qa.segment_detail(tenant_code, segment_code=segment_code, lang=lang)
    except qa.QANotFound as e:
        _qa_404(e)


@app.get("/api/v1/qa/segment-trend")
def qa_segment_trend(tenant_code: str, segment_code: str = "",
                     road_name: str = "", months: int = 12, lang: str = ""):
    """㉑ 历史病害 × 月均高温/低温/降雨/交通量（同一时间轴，用于三图联动）"""
    qa = _qa_prepare(tenant_code)
    return qa.segment_trend(tenant_code, segment_code=segment_code, road_name=road_name,
                            months=months, lang=lang)


@app.get("/api/v1/qa/slice-plans")
def qa_slice_plans(tenant_code: str, road_name: str = "", lang: str = "",
                   limit: int = 500, offset: int = 0):
    """㉒ 路段级养护方案 **按百米桩切分**（每条含方案、造价、资源、工期）"""
    qa = _qa_prepare(tenant_code)
    return qa.slice_plans(tenant_code, road_name=road_name, lang=lang,
                          limit=limit, offset=offset)


@app.get("/api/v1/qa/stake-curve")
def qa_stake_curve(tenant_code: str, road_name: str = "", lang: str = ""):
    """㉓ 底部桩号病害曲线（按「道路 + 百米桩」聚合，带经纬度供点击联动地球屏）"""
    qa = _qa_prepare(tenant_code)
    return qa.stake_curve(tenant_code, road_name=road_name, lang=lang)


@app.get("/api/v1/qa/ref-dict")
def qa_ref_dict(tenant_code: str, domain: str = "", lang: str = ""):
    """㉔ 参考词典（8 个域：病种/等级/成因轴/行政区/设施类/特殊类型/服务方/方案类）"""
    qa = _qa_prepare(tenant_code)
    return qa.ref_dict(tenant_code, domain=domain, lang=lang)


@app.get("/api/v1/qa/manual-list")
def qa_manual_list(tenant_code: str, road_name: str = "", severity: str = "",
                   defect_type: str = "", ai_defect_code: str = "", q: str = "", lang: str = "",
                   limit: int = 50, offset: int = 0):
    """㉕ 人工巡检清单（`qa_manual_inspection` 339 条，带经纬度/资产/缺陷类型/严重度）

    演示大屏左栏「病害功能 → 人工巡检数据管理」用它，同时喂地图上的 `manual:` 点位层。
    `ai_defect_code` 为 **AI 视觉复核**病种过滤（`qa_manual_photo` 逐张分析的汇总）。
    """
    qa = _qa_prepare(tenant_code)
    return qa.manual_list(tenant_code, road_name=road_name, severity=severity,
                          defect_type=defect_type, ai_defect_code=ai_defect_code, q=q, lang=lang,
                          limit=limit, offset=offset)


@app.get("/api/v1/qa/manual-detail")
def qa_manual_detail(tenant_code: str, object_id: str, lang: str = ""):
    """㉖ 单条人工巡检详情（居中弹框：资产/缺陷/严重度/SLA/尺寸/位置/备注

    + **现场照片墙**（`photos`，逐张带 AI 视觉结论）
    + **源文件匹配元数据**（`match`，来自 `_MATCH_INFO.txt`）
    + **成因雷达与三型方案**（`analysis`，与 AI 病害详情同一套复用口径））
    """
    qa = _qa_prepare(tenant_code)
    try:
        return qa.manual_detail(tenant_code, object_id=object_id, lang=lang)
    except qa.QANotFound as e:
        _qa_404(e)


@app.get("/api/v1/qa/facility-summary")
def qa_facility_summary(tenant_code: str, category: str = "", lang: str = ""):
    """㉗ 设施类别卡（演示大屏左栏「设施功能」两列卡片：类别名 + 数量 + 提供方）"""
    qa = _qa_prepare(tenant_code)
    return qa.facility_summary(tenant_code, category=category, lang=lang)


@app.get("/api/v1/qa/facility-metrics")
def qa_facility_metrics(tenant_code: str, device_code: str = "", device_type: str = "",
                        lang: str = ""):
    """㉘ 设施详情：亮 / 灭 / 亮灯率 / 故障 四个 KPI + 满灭次数统计（kWh）+ 能耗序列"""
    qa = _qa_prepare(tenant_code)
    try:
        return qa.facility_metrics(tenant_code, device_code=device_code,
                                   device_type=device_type, lang=lang)
    except qa.QANotFound as e:
        _qa_404(e)


@app.get("/api/v1/qa/lcms-radar")
def qa_lcms_radar(tenant_code: str, road_name: str = "", segment_code: str = "",
                  lang: str = "", top: int = 6):
    """㉙ LCMS 雷达（6 轴 = LCMS 病种占比）+ 该范围 LCMS 评分/加权/密度"""
    qa = _qa_prepare(tenant_code)
    return qa.lcms_radar(tenant_code, road_name=road_name, segment_code=segment_code,
                         lang=lang, top=top)
