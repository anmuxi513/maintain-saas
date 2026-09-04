# -*- coding: utf-8 -*-
"""FastAPI 入口：养护管理 SaaS API"""
import json
import sys
import time
import uuid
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

# 导入任务暂存（开发期内存态；生产切 Celery/DB）
_import_tasks: dict = {}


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
    answer: str
    llm_latency_s: float
    eval_tokens: int
    model: str
    mode: str = "full"   # full / fast
    level: str = "full"  # fast_l0 / fast_l1 / fast_l2 / full / refuse（fast 自动升级后的实际档位）
    upgraded: bool = False  # fast 模式是否发生过自动升级
    evidence: dict = {}  # 证据强度 {score, band, basis, same_n, case}
    provider: str = "local"  # local / deepseek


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
    return ask_pipeline.ask(req.query, req.tenant_id, mode=req.mode, provider=req.llm_provider)


@app.post("/api/v1/ask/stream")
def ask_stream(req: AskRequest):
    """SSE 流式提问：先发 search 事件，再逐段发 token 事件，最后发 done 事件"""
    def event_stream():
        for ev in ask_pipeline.ask_stream(req.query, req.tenant_id, mode=req.mode,
                                          provider=req.llm_provider):
            data = json.dumps(ev["data"], ensure_ascii=False)
            yield f"event: {ev['event']}\ndata: {data}\n\n"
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
    """删除租户：删元数据 + 删其 Qdrant 向量集合"""
    removed = db.delete_tenant(tenant_id)
    if not removed:
        raise HTTPException(status_code=404, detail="租户不存在")
    # 清理向量集合（存在则删；不存在静默）
    try:
        client = retrieval.get_client()
        client.delete_collection(removed["collection"])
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
def price_items(keyword: str = "", chapter: str = ""):
    """细目清单查询：按关键词/章节筛选（供前端"细目清单"页浏览）
    返回所有细目（含层级），可按名称关键词或章节号过滤
    """
    from app.services import price
    ps = price.price_service
    # 用 JSON 原始数据（含层级）而非平铺
    data = json.loads(Path(price.PRICE_FILE).read_text(encoding="utf-8"))
    chapters = []
    for ch in data.get("chapters", []):
        if chapter and chapter not in ch.get("no", "") and chapter not in ch.get("name", ""):
            continue
        ch_out = {**ch, "items": _filter_price_items(ch.get("items", []), keyword)}
        # 过滤后若没有匹配项，保留章节但标空（或整章跳过）
        if keyword and not _count_price_items(ch_out["items"]):
            continue
        chapters.append(ch_out)
    return {"chapters": chapters, "stats": data.get("stats", {})}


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
