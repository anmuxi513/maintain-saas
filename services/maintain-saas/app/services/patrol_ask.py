# -*- coding: utf-8 -*-
"""巡查病害 → 问答（WP3 案例库 / WP4 问诊 / WP5 清单）。

职责
1. **案例库**：把 BVR 巡查记录转成租户案例（含处置工艺 + 标准单价），向量化写入
   `collection_tenant_{code}` → 让速答从 L2/L3 升到 L0/L1，并用本租户价格体系。
2. **问诊**：一条病害 → 拼合规提问 → 调 `ask_pipeline` → 回显"系统理解为…" + 留痕。
3. **清单**：为租户建细目清单（可从公共复制），使金额来源标注为本租户合同清单。

隔离与合规红线（务必保持）：
- 只处理 `tenant_code` 指定的租户数据；案例 payload 必带 `tenant_id`；
- 单价只来自细目清单（**绝不由模型生成**）；数量缺失时不编造（金额落"待踏勘"）；
- 所有合成案例都打 `source=bvr_synthesized` / `rule_based` 标记，回答中可追溯。
"""
import time
import uuid

from app import config
from app.services import patrol_store

# 病种 → 默认施工工艺（案例"处置方式"字段；BVR 的 dispose_type 只是处置归类，不含工艺）
DEFAULT_TREATMENT = {
    "pothole": "冷补料修补（切割成型→清理坑槽→摊铺冷补料→压实成型）",
    "crack": "开槽灌缝（沿线开槽→清缝除尘→灌缝胶填充→养护开放交通）",
    "crack_alligator": "开槽灌缝＋局部稀浆封层",
    "patch": "局部挖补（切割边界→清除旧料→摊铺新料→压实）",
    "settlement": "基层压浆补强＋面层修复（钻孔注浆→稳板→面层修补）",
    "rut": "铣刨重铺或基层压浆补强",
    "raveling": "改性沥青封缝/表面处治（清扫→洒布→压实）",
    "blowup": "局部挖补＋接缝处理",
    "faulting": "错台磨平/局部凿除重筑",
    "block_crack": "开槽灌缝＋局部封层（待业务确认是否挂价）",
}

# 类别 → 是否入案例库（只把"路面病害"做成养护案例；交安设施/污染另走方案）
CASE_CATEGORY = "路面病害"


def unit_price_for(disease_name: str, tenant_code: str, road_type: str = "沥青") -> dict:
    """取病种的标准单价（走细目清单：本租户清单优先 → 公共清单）。
    单位不符时返回 candidate 中的单价（例如裂缝类按米、补丁按平方米）。"""
    from app.services import price_store
    for q in (f"{road_type}路面{disease_name}，面积约1平方米，费用？",
              f"{road_type}路面{disease_name}，长度约1米，费用？"):
        r = price_store.estimate(q, tenant_code=tenant_code)
        if r.get("matched"):
            return {"unit_price": r.get("unit_price"), "unit": r.get("unit"),
                    "item_no": r.get("item_no"), "item_name": r.get("item_name"),
                    "source": r.get("source"), "matched": True}
        cand = r.get("candidate")
        if cand:
            return {"unit_price": cand.get("price"), "unit": cand.get("unit"),
                    "item_no": cand.get("no"), "item_name": cand.get("name"),
                    "source": r.get("source") or "candidate", "matched": False,
                    "reason": r.get("reason")}
    return {"unit_price": None, "unit": "", "matched": False, "reason": "未匹配到细目"}


def build_case_text(rec: dict, treat: str, price: dict) -> str:
    """巡查记录 → 案例正文（与 import_excel.build_case_markdown 同构，便于检索/评分）"""
    level = {1: "轻", 2: "中", 3: "重"}.get(rec.get("risk_level"), "")
    up = price.get("unit_price")
    unit = price.get("unit") or ""
    return (
        f"## 养护案例（巡查来源）\n"
        f"- 项目：{rec.get('road_name') or ''}（{str(rec.get('risk_time') or '')[:4]}）\n"
        f"- 路面类型：沥青\n"
        f"- 病害：{rec.get('disease_name') or ''}（{level}）\n"
        f"- 位置：{rec.get('stake') or ''}\n"
        f"- 面积：待现场计量\n"
        f"- 养护方案：{treat}\n"
        f"- 施工工序：{treat}\n"
        f"- 单价：{up if up is not None else '待定'} 元/{unit}，总价：待计量\n"
        f"- 备注：来源 BVR 巡查数据（dispose_type={rec.get('dispose_type')}），"
        f"方案为系统按病种推荐，单价来自细目清单"
    )


def collect_case_records(tenant_code: str, only_maintained: bool = True,
                        dedup: bool = True) -> list[dict]:
    """取可入案例库的巡查记录（默认只取"日常养护"= 真实处置过的），并按关联规则去重"""
    from app import db
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        ph = "%s" if db.is_pg() else "?"
        args: list = [tenant_code, CASE_CATEGORY]
        if only_maintained:
            args.append("1")
        cur.execute(f"""
            SELECT p.risk_id, p.road_name, p.stake, p.risk_level, p.dispose_type, p.risk_time,
                   p.children_risk_type, m.risk_type_name, m.disease_code, m.disease_name,
                   m.item_no, m.category, m.accociation_day, m.accociation_mile
            FROM patrol_risk_point p
            LEFT JOIN bvr_risk_type_map m ON m.risk_type = p.children_risk_type
            WHERE p.tenant_code = {ph} AND coalesce(m.category,'') = {ph}
              {f"AND p.dispose_type = {ph}" if only_maintained else ""}
            ORDER BY p.risk_time
        """, tuple(args))
        rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    if not dedup:
        return rows
    # 按"同路段 + 同病种 + 关联天数（默认 90 天）"去重：同一处病害只留一条案例
    import datetime
    kept: list[dict] = []
    last: dict = {}
    for r in rows:
        if not r.get("disease_code"):
            continue
        key = (r.get("road_name"), r.get("disease_code"))
        t = r.get("risk_time")
        if isinstance(t, str):
            try:
                t = datetime.datetime.fromisoformat(t.replace("Z", "").split("+")[0])
            except Exception:
                t = None
        win = int(r.get("accociation_day") or 90)
        prev = last.get(key)
        if prev is not None and t is not None and win > 0 and (t - prev).days < win:
            continue
        last[key] = t if t is not None else prev
        kept.append(r)
    return kept


def upsert_cases(tenant_code: str, dedup: bool = True, with_rule_cases: bool = True,
                 limit: int | None = None, only_maintained: bool = True) -> dict:
    """生成并写入租户案例库（幂等：point_id 由稳定键派生）

    only_maintained=True：只用 BVR 中"日常养护"（dispose_type=1）的真实处置记录建案；
    only_maintained=False：该租户没有处置字段时（如 blcd 全为空），用全部路面病害记录建案
    （案例方案为系统按病种推荐，单价来自细目清单，payload 打 source 标记）。
    """
    from app.services import retrieval
    recs = collect_case_records(tenant_code, only_maintained=only_maintained, dedup=dedup)
    if limit:
        recs = recs[:limit]
    docs, pays, seen = [], [], set()
    t0 = time.time()
    dist_priced = 0
    for r in recs:
        dname = r.get("disease_name") or ""
        if not r.get("disease_code"):
            continue
        price = unit_price_for(dname, tenant_code)
        treat = DEFAULT_TREATMENT.get(r["disease_code"], f"{dname}按规范工艺处置")
        key = f"bvr-{tenant_code}-{r['road_name']}-{r['disease_code']}-{r['risk_id']}"
        pid = str(uuid.uuid5(uuid.NAMESPACE_URL, key))
        if pid in seen:
            continue
        seen.add(pid)
        docs.append(build_case_text(r, treat, price))
        pays.append({
            "ref": key, "point_id": pid, "tenant_id": tenant_code,
            "project": f"{r.get('road_name') or ''}（巡查）",
            "disease_type": dname, "disease_code": r["disease_code"],
            "disease_level": {1: "轻", 2: "中", 3: "重"}.get(r.get("risk_level"), ""),
            "road_type": "沥青",
            "treatment": treat,
            "unit_price": str(price.get("unit_price") or ""),
            "area": "", "year": str(r.get("risk_time") or "")[:4],
            "source": "bvr_synthesized", "src_risk_id": r["risk_id"],
            "stake": r.get("stake") or "",
        })
        if price.get("unit_price"):
            dist_priced += 1

    # 规则案例：按"病种 × 等级"补齐（覆盖没有真实处置记录的组合）
    rule_n = 0
    if with_rule_cases:
        combos = set()
        for r in recs:
            if r.get("disease_code"):
                combos.add((r["disease_code"], r.get("disease_name") or "", r.get("risk_level")))
        for dcode, dname, lv in sorted(combos, key=lambda x: (x[0], x[2] or 0)):
            price = unit_price_for(dname, tenant_code)
            treat = DEFAULT_TREATMENT.get(dcode, f"{dname}按规范工艺处置")
            key = f"rule-{tenant_code}-{dcode}-{lv}"
            pid = str(uuid.uuid5(uuid.NAMESPACE_URL, key))
            if pid in seen:
                continue
            seen.add(pid)
            docs.append(build_case_text({"disease_name": dname, "risk_level": lv,
                                         "road_name": "规则案例", "risk_time": ""}, treat, price))
            pays.append({"ref": key, "point_id": pid, "tenant_id": tenant_code,
                         "project": "规则案例", "disease_type": dname, "disease_code": dcode,
                         "disease_level": {1: "轻", 2: "中", 3: "重"}.get(lv, ""),
                         "road_type": "沥青", "treatment": treat,
                         "unit_price": str(price.get("unit_price") or ""),
                         "area": "", "year": "", "source": "rule_based"})
            rule_n += 1

    client = retrieval.get_client()
    collection = f"collection_tenant_{tenant_code}"
    n = retrieval.upsert_documents(client, collection, docs, pays) if docs else 0
    return {"tenant_code": tenant_code, "collection": collection,
            "cases": n, "from_records": len(recs), "rule_cases": rule_n,
            "with_price": dist_priced, "cost_ms": int((time.time() - t0) * 1000)}


def purge_cases(tenant_code: str) -> dict:
    """删除本模块写入的案例（按 payload.source 过滤，仅动本租户集合）"""
    from qdrant_client.http import models as qm
    from app.services import retrieval
    client = retrieval.get_client()
    collection = f"collection_tenant_{tenant_code}"
    try:
        client.delete(collection_name=collection, points_selector=qm.FilterSelector(filter=qm.Filter(
            must=[qm.FieldCondition(key="source", match=qm.MatchAny(any=["bvr_synthesized", "rule_based"]))])))
    except Exception as e:
        return {"tenant_code": tenant_code, "ok": False, "error": str(e)}
    return {"tenant_code": tenant_code, "ok": True, "collection": collection}


# ---------------- 问诊（WP4） ----------------

def ask_risk(tenant_code: str, risk_id: str, qty: float | None = None, unit: str = "",
             road_type: str = "沥青", mode: str = "fast", provider: str = "local") -> dict:
    """一条巡查病害 → 养护方案 + 金额（回显提问与映射，留痕）"""
    from app import db
    from app.services import ask_pipeline
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        ph = "%s" if db.is_pg() else "?"
        cur.execute(f"""
            SELECT p.risk_id, p.road_name, p.stake, p.risk_level, p.dispose_type, p.risk_time,
                   p.children_risk_type, m.risk_type_name, m.disease_code, m.disease_name,
                   m.item_no, m.category
            FROM patrol_risk_point p
            LEFT JOIN bvr_risk_type_map m ON m.risk_type = p.children_risk_type
            WHERE p.tenant_code = {ph} AND p.risk_id = {ph}""", (tenant_code, str(risk_id)))
        row = cur.fetchone()
        rec = dict(row) if row else None
    finally:
        conn.close()
    if not rec:
        return {"found": False, "reason": f"未找到该租户的巡查记录（tenant={tenant_code}, risk_id={risk_id}）"}

    dname = rec.get("disease_name") or rec.get("risk_type_name") or "路面病害"
    level = {1: "轻", 2: "中", 3: "重"}.get(rec.get("risk_level"), "")
    warnings = []
    if not rec.get("disease_code") or not rec.get("item_no"):
        warnings.append(f"该类型（{rec.get('risk_type_name') or rec.get('children_risk_type')}）"
                        f"未配置细目单价 → 只出方案，金额待现场踏勘")
    # 单位校验提示：该病种按什么单位计价（裂缝/补丁类按米，坑槽类按平方米）
    # 注意：用户可写"米/m/延米"，必须**先归一化**再比较，否则会误报
    from app.services import price as _price
    exp = unit_price_for(dname, tenant_code, road_type)
    if exp.get("unit_price") and qty and unit:
        exp_unit = exp.get("unit") or ""
        u_in = _price._normalize_unit(unit)
        u_ex = _price._normalize_unit(exp_unit)
        if u_ex and u_in and u_in != u_ex:
            warnings.append(f"该病种按「{exp_unit}」计价（细目 {exp.get('item_no')} "
                            f"{exp.get('item_name')} {exp.get('unit_price')} 元/{exp_unit}），"
                            f"请按 {exp_unit} 提供数量；当前按 {unit} 计算不出金额")
    qty_txt = ""
    if qty and unit:
        qty_txt = f"，约{qty}{unit}"
    query = f"{road_type}路面{rec.get('road_name') or ''}{dname}{level}度{qty_txt}，怎么处理？费用？"
    query = query.replace("度，", "，").replace("度度", "度")

    result = ask_pipeline.ask(query, tenant_id=tenant_code, mode=mode, provider=provider)
    advice_id = patrol_store.log_advice(
        tenant_code, str(risk_id), query, result, disease_code=rec.get("disease_code") or "",
        disease_name=dname, road_name=rec.get("road_name") or "", qty=qty, unit=unit)
    return {
        "found": True, "advice_id": advice_id,
        "query": query,                                  # ★ 回显：可核对"系统把病害理解成了什么"
        "mapped": {"risk_type": rec.get("children_risk_type"), "type_name": rec.get("risk_type_name"),
                   "disease_code": rec.get("disease_code"), "disease_name": dname,
                   "item_no": rec.get("item_no"), "category": rec.get("category"),
                   "level": level, "road": rec.get("road_name"), "stake": rec.get("stake")},
        "warnings": warnings,
        **result,
    }


def create_price_list(tenant_code: str, name: str = "", copy_from_public: bool = True) -> dict:
    """WP5：为租户建细目清单（默认从公共清单复制），使金额来源标注为「本租户合同清单」"""
    from app.services import price_store
    existing = price_store.get_list_by_code(tenant_code)
    if existing:
        return {"created": False, "reason": "该租户已存在清单", "list": price_store._list_brief(existing)}
    lst = price_store.create_list(
        tenant_code, name=name or f"{tenant_code} 合同细目清单（暂用公共价，待合同价替换）",
        copy_from="public" if copy_from_public else None)
    return {"created": True, "list": price_store._list_brief(lst)}
