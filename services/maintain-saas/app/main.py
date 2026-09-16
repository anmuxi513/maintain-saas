# -*- coding: utf-8 -*-
"""FastAPI 入口：养护管理 SaaS API"""
import json
import sys
import time
import uuid
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from app import db
from app.services import ask_pipeline
from app.services import import_excel
from app.services import planning
from app.services import price_store
from app.services import retrieval

app = FastAPI(title="养护管理 SaaS API", version="0.1.0")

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
    生成器内部异常（例如本地 Ollama 也挂了）会转成**可读的 SSE 事件**再收尾，避免断流。"""

    def event_stream():
        try:
            for ev in ask_pipeline.ask_stream(req.query, req.tenant_id, mode=req.mode,
                                              provider=req.llm_provider):
                yield _sse(ev)
        except Exception as exc:  # noqa: BLE001
            for ev in _stream_error_events(exc):
                yield _sse(ev)
    return StreamingResponse(event_stream(), media_type="text/event-stream")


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
#   POST /api/v1/cause/analyze    单路段分析（程序特征 + LLM 结构化归因）
#   POST /api/v1/cause/batch      批量分析（后台线程 + 任务查询）
#   GET  /api/v1/cause/batch/{task_id}
#   GET  /api/v1/cause/results    历史结果列表
#   GET  /api/v1/cause/result     单条完整结果（含六段自然语言）
# ============================================================
_cause_tasks: dict = {}


class CauseAnalyzeRequest(BaseModel):
    tenant_code: str
    segment_id: str = ""          # 形如 "S20|S20_K224"；也可用 road_name + stake 指定
    road_name: str = ""
    stake: str = ""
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


def _cause_run(tenant_code: str, segment: dict, provider: str, save: bool) -> dict:
    from app.services import cause_analysis as ca
    from app.services import cause_features as cf
    feat = cf.build_features(tenant_code, segment)
    payload = ca.analyze(feat, provider=provider, save=save)
    try:
        feats = cf.digest(feat)          # 程序算的指标摘要（前端展示，可核验）
    except Exception:
        feats = {}
    return {"segment_id": feat["segment_id"], "payload": payload, "features": feats}


@app.post("/api/v1/cause/analyze")
def cause_analyze(req: CauseAnalyzeRequest):
    """单路段成因分析：程序算全部指标 → LLM 只做归因表述（严格 JSON + 校验重试）"""
    from app.services import cause_features as cf
    from app.services import cause_store as cs

    cs.ensure_schema()
    pts = cf.load_points(req.tenant_code)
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


@app.post("/api/v1/cause/batch")
def cause_batch(req: CauseBatchRequest):
    """批量分析（后台线程执行；单批上限 3 个路段，deepseek 下约 15s/段）"""
    import threading

    from app.services import cause_features as cf
    from app.services import cause_store as cs

    cs.ensure_schema()
    task_id = str(uuid.uuid4())[:8]
    n = max(1, min(int(req.limit), 3))
    _cause_tasks[task_id] = {"status": "running", "total": n, "done": 0,
                             "items": [], "created_at": time.time()}

    def _worker():
        try:
            pts = cf.load_points(req.tenant_code)
            segs = cf.aggregate_segments(pts, min_points=req.min_points)[:n]
            for s in segs:
                r = _cause_run(req.tenant_code, s, req.provider, req.save)
                m = r["payload"].get("_meta") or {}
                _cause_tasks[task_id]["items"].append({
                    "segment_id": r["segment_id"],
                    "top_cause": ((r["payload"].get("cause_hypotheses") or [{}])[0].get("cause")),
                    "top_confidence": ((r["payload"].get("cause_hypotheses") or [{}])[0].get("confidence")),
                    "provider": m.get("provider"), "degraded": m.get("degraded"),
                })
                _cause_tasks[task_id]["done"] += 1
            _cause_tasks[task_id]["status"] = "success"
        except Exception as e:  # noqa: BLE001
            _cause_tasks[task_id]["status"] = "failed"
            _cause_tasks[task_id]["error"] = f"{type(e).__name__}: {e}"

    threading.Thread(target=_worker, daemon=True).start()
    return _cause_tasks[task_id] | {"task_id": task_id}


@app.get("/api/v1/cause/batch/{task_id}")
def cause_batch_status(task_id: str):
    t = _cause_tasks.get(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    return t | {"task_id": task_id}


@app.get("/api/v1/cause/results")
def cause_results(tenant_code: str, limit: int = 50):
    """历史分析结果列表（留痕：含 provider / data_source / 置信度 / 时间）"""
    from app.services import cause_store as cs
    cs.ensure_schema()
    rows = cs.list_results(tenant_code, limit=max(1, min(limit, 200)))
    return {"tenant_code": tenant_code, "count": len(rows), "results": rows}


@app.get("/api/v1/cause/result")
def cause_result(tenant_code: str, segment_id: str):
    """单条完整结果（payload + 六段自然语言）"""
    from app.services import cause_store as cs
    r = cs.get_result(tenant_code, segment_id)
    if not r:
        raise HTTPException(status_code=404, detail="无该路段的分析结果，请先调用 /api/v1/cause/analyze")
    return r
