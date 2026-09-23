# -*- coding: utf-8 -*-
"""细目清单价格服务：病害→细目映射 + 单位解析校验 + 金额计算
数据源：`data/price_list.json`（从《细目清单列表.xlsx》全量解析）

取价规则（由调用方执行）：租户历史价 > 细目清单标准价 > 无价提示

★ 口径来源（2026-09 收敛）
-------------------------
"病害 → 工艺档位 → 细目"的映射**只此一份**，在 `app/services/disease_treatment.py`：
  · 病害码 ↔ 中文名 / 病害码 → 工艺族 / (病害码 × 等级) → 档位（含 qty_ratio）/ 工程量模型
  · 关键词 → 细目候选（本文件原来自带的那张 `DISEASE_MAP` 已迁入该模块）
  · 文本 → 病害码/等级/数量 的归一化入口
本文件只负责"**用哪份清单、按什么单位、算什么金额**"，不再持有映射表，
从而与大屏路径（`plan_catalog`）共用同一档位口径，不会各算一套。

依赖方向：price → disease_treatment（单向）；`price_store` 只在上面加"租户清单优先"的取价链。
"""
import json
from pathlib import Path

from app.services import disease_treatment as dt

PRICE_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "price_list.json"

# ============================================================
# 映射表（唯一权威 = disease_treatment，此处只做**引用**，不再各自维护一份）
# ============================================================
DISEASE_MAP = dt.KEYWORD_ITEM_MAP            # 关键词 → [(细目编号, 条件dict)]
FALLBACK_KEYWORDS = dt.FALLBACK_KEYWORDS     # 关键词兜底（按细目名称模糊匹配）
NO_PRICE_DISEASES = dt.NO_PRICE_DISEASES     # 业务确认"单列病种、暂不挂价"

# ============================================================
# 单位体系：归一化 + 解析（同样来自唯一权威模块）
# ============================================================
UNIT_ALIAS = dt.UNIT_ALIAS
_ALIAS_TO_UNIT = dt.ALIAS_TO_UNIT
QTY_UNIT_RE = dt.QTY_UNIT_RE     # query 中提取 数量+单位
LEVEL_RE = dt.LEVEL_RE           # 病害等级提取（轻/中/重）
ROADTYPE_RE = dt.ROADTYPE_RE     # 路面类型提取（沥青/水泥/混凝土/砼）


def _normalize_unit(u: str) -> str:
    """把细目单位（如 '立方米(m³)' 'm²' 'km·次'）归一化为标准单位（委托唯一权威模块）"""
    return dt.normalize_unit(u)


class PriceService:
    """细目清单取价服务。
    - 默认（items=None）：从 data/price_list.json 加载（公共清单的种子数据 / 兜底数据源）
    - items=[{item_no,item_name,unit,price,chapter_no,chapter_name}]：从数据库行构建（租户/公共清单）
    """

    def __init__(self, items=None, source: str = "json"):
        self.items = []       # 平铺所有带价细目（可计价）
        self.by_no = {}
        self.all_by_no = {}   # 全部细目（含未定价），供浏览/校验
        self.source = source  # json | db
        if items is None:
            self._load()
        else:
            self._load_rows(items)

    def _load(self):
        if not PRICE_FILE.exists():
            raise FileNotFoundError(f"细目清单文件不存在: {PRICE_FILE}")
        data = json.loads(PRICE_FILE.read_text(encoding="utf-8"))
        for ch in data.get("chapters", []):
            self._flatten(ch.get("items", []), ch)

    def _load_rows(self, rows: list):
        """从数据库行构建（price_items 表）：unit 保留原样（含括号单位），chapter 展示与 JSON 同构"""
        for r in rows:
            raw_price = r.get("price")
            price_val = float(raw_price) if raw_price is not None else None
            rec = {
                "no": str(r.get("item_no", "")),
                "name": str(r.get("item_name", "")),
                "unit": str(r.get("unit") or ""),
                "price": price_val,
                "chapter": f"{r.get('chapter_no') or ''} {r.get('chapter_name') or ''}".strip(),
            }
            if not rec["no"]:
                continue
            self.all_by_no[rec["no"]] = rec
            if price_val:  # 与 JSON 版一致：0 价/未定价不参与取价
                self.items.append(rec)
                self.by_no[rec["no"]] = rec

    def _flatten(self, items, ch):
        for it in items:
            if it.get("price") is not None and it["price"] != 0:
                rec = {
                    "no": it["no"], "name": it["name"], "unit": it.get("unit", ""),
                    "price": it["price"], "chapter": f"{ch.get('no','')} {ch.get('name','')}",
                }
                self.items.append(rec)
                self.by_no[it["no"]] = rec
                self.all_by_no[it["no"]] = rec
            elif it.get("no"):
                self.all_by_no[it["no"]] = {
                    "no": it["no"], "name": it.get("name", ""), "unit": it.get("unit", ""),
                    "price": it.get("price"), "chapter": f"{ch.get('no','')} {ch.get('name','')}",
                }
            self._flatten(it.get("children", []), ch)

    # ---- 基础查询 ----
    def get(self, item_no: str) -> dict | None:
        return self.by_no.get(item_no)

    def search_by_name(self, keyword: str, limit: int = 5) -> list[dict]:
        hits = [r for r in self.items if keyword in r["name"]]
        return hits[:limit]

    # ---- 核心：按病害描述估算金额 ----
    def estimate(self, query: str, quantity: float | None = None, unit_hint: str = ""):
        """从 query 解析病害/数量/单位/等级，匹配细目并计算金额。

        取价口径（第 3 条收敛后，与大屏 `plan_catalog` 同源）：
          ① 文本经唯一映射模块归一化出**病害码 + 等级**；
          ② 取 `disease_treatment.tier_for(码, 等级, 经济型)` 的档位细目
             （与大屏切片命中同一张档位表；单位不符时退回关键词表，见 `_match_item`）；
             没有档位的条目（护栏/标线/绿化… 设施细目）仍走唯一的关键词表；
          ③ 工程量：**优先用户口述数量**（面积/体积/延米，含"30平"这类口语写法）；
             用户没口述数量、且在问价时，才用该档位的最小工程量兜底（口径来自唯一档位表）。

        返回: {"matched": bool, "item_no", "item_name", "unit_price", "unit",
               "total", "detail", "reason"}，并附口径留痕：
               `qty_source`（user/model_min）与 `match_source`（tier/keyword/…）。
        """
        # 1. 解析 query（唯一归一化入口：关键词 / 病害码 / 等级 / 路面类型 / 数量单位）
        q = query.strip()
        norm = dt.normalize_text(q)
        disease = norm["keyword"]
        qty, qty_unit = norm["qty"], norm["unit"]

        # 数量：优先入参，其次 query 里口述的数量（含"30平"这类口语面积写法）
        if quantity is not None:
            qty = quantity
        elif qty is None and norm["qty_fallback"] is not None:
            qty, qty_unit = norm["qty_fallback"], norm["unit_fallback"]
        if unit_hint:
            qty_unit = unit_hint

        # 口述数量缺失时的兜底：**只有在问价**、且能归一化出病害码并命中档位时，
        # 才用档位的最小工程量（口径与大屏 MIN_QTY 同源）；
        # 否则保持原样返回"请补充数量"——纯技术问答不得被强行加上金额。
        qty_source = "user" if qty is not None else ""
        if qty is None and norm["has_tier"] and dt.wants_price(q):
            tier_hint = dt.tier_for(norm["code"], norm["level_num"], dt.ASK_PLAN_CLASS)
            if tier_hint:
                qty = float(tier_hint["qty_model"]["min_qty"])
                qty_unit = ""
                qty_source = "model_min"

        if qty is None:
            return {"matched": False, "reason": "未识别到数量/面积，请补充如'面积约40平米'"}

        # 2. 匹配细目（档位表优先 + 关键词表兜底）
        item, how = self._match_item(norm, query=q, qty_unit=qty_unit)

        # 2.1 单列病种（业务确认暂不挂价）→ 明确不匹配，禁止兜底模糊命中
        #     仅当"未识别到其他可计价病种"且提问里出现这些词时才拦截，
        #     避免"裂缝附近有补丁"这类复合描述被误挡
        if (disease in NO_PRICE_DISEASES) or (not disease and any(k in q for k in NO_PRICE_DISEASES)):
            return {
                "matched": False,
                "reason": "该病害类型（补丁/块状裂缝）暂未配置细目单价，"
                          "已按业务确认单列，仅提供处置方案",
            }

        # 3. 单位校验（双向归一化：用户单位 与 细目单位都转标准单位比较）
        if item and qty_unit:
            std_qty_unit = _ALIAS_TO_UNIT.get(qty_unit, qty_unit)
            std_item_unit = _normalize_unit(item["unit"])
            if std_qty_unit != std_item_unit:
                return {
                    "matched": False,
                    "reason": f"单位不符：您给的是{qty_unit}，细目[{item['no']} {item['name']}]计价单位是{item['unit']}，请确认",
                    "candidate": item,
                }

        if not item:
            return {"matched": False, "reason": "未匹配到对应细目单价"}

        total = round(item["price"] * qty, 2)
        out = {
            "matched": True,
            "item_no": item["no"], "item_name": item["name"],
            "unit_price": item["price"], "unit": item["unit"],
            "quantity": qty, "total": total,
            "detail": f"{item['no']} {item['name']}，单价{item['price']}元/{item['unit']} × {qty}{item['unit']}",
            "chapter": item["chapter"],
            "qty_source": qty_source,
            "match_source": how,
        }
        if norm["code"]:
            tier = dt.tier_for(norm["code"], norm["level_num"], dt.ASK_PLAN_CLASS) or {}
            out["disease"] = {"code": norm["code"], "name": dt.name_of(norm["code"]),
                              "level": norm["level_num"]}
            out["tier"] = {"plan_code": tier.get("plan_code"), "plan_name": tier.get("plan_name"),
                           "plan_class": dt.ASK_PLAN_CLASS, "group": tier.get("group")}
        return out

    # ---- 内部工具（解析全部委托唯一权威模块）----
    def _detect_disease(self, q: str) -> str:
        return dt.detect_keyword(q)

    def _detect_level(self, q: str) -> str:
        return dt.detect_level(q)

    def _detect_road_type(self, q: str) -> str:
        return dt.detect_road_type(q)

    def _extract_qty_unit(self, q: str):
        return dt.extract_qty_unit(q)

    def _match_item(self, norm: dict, query: str = "", qty_unit: str = ""):
        """匹配细目，返回 (细目记录 | None, 口径来源)。

        ① 有病害码 → 先用**唯一档位表**（与大屏同源）；口述单位与档位细目单位相符就用档位细目。
        ② 档位细目单位与口述单位不符（例如"龟裂 500 米"而档位按 m² 计量）→ 退回关键词表，
           保证"按延米提问"的既有行为不变；仍不符时由调用方给出"单位不符"提示。
        ③ 没有档位的条目（设施细目 护栏/标线/绿化/除雪/台班…）→ 关键词表。

        口径来源：tier / tier_unit_fallbk / keyword / keyword_blur。
        """
        tier_items = dt.tier_items(norm.get("code"), norm.get("level_num"), dt.ASK_PLAN_CLASS) \
            if norm.get("has_tier") else []
        if tier_items:
            recs = [r for r in (self.get(no["item_no"]) for no in tier_items) if r]
            if recs:
                if not qty_unit:
                    return recs[0], "tier"
                std_user = _ALIAS_TO_UNIT.get(qty_unit, qty_unit)
                hit = next((r for r in recs if _normalize_unit(r["unit"]) == std_user), None)
                if hit:
                    return hit, "tier"
        rec, how = self._match_by_keyword(norm.get("keyword", ""), norm.get("level", ""),
                                          norm.get("road_type", ""), query)
        if rec is not None and tier_items:
            return rec, "tier_unit_fallbk"
        return rec, how

    def _match_by_keyword(self, disease: str, level: str, road_type: str, query: str = ""):
        """关键词表匹配：按条件过滤，返回第一个符合的带价细目
        query 用于兜底搜索（在完整提问里搜细目关键词）
        """
        candidates = dt.keyword_candidates(disease)
        if not candidates:
            # 关键词兜底：在完整 query 中搜（而非空 disease）
            search_src = query or disease
            for kw in FALLBACK_KEYWORDS:
                if kw in search_src:
                    hits = self.search_by_name(kw, limit=3)
                    if hits:
                        return hits[0], "keyword_blur"
            # 全名兜底：把 query 里的病害词直接搜细目名
            if search_src:
                hits = self.search_by_name(search_src[:10], limit=3)
                if hits:
                    return hits[0], "keyword_blur"
            return None, ""

        for no, cond in candidates:
            rec = self.get(no)
            if not rec:
                continue
            # 条件过滤
            if cond.get("road_type") and road_type and cond["road_type"] != road_type:
                continue
            if cond.get("level") and level and cond["level"] != level:
                continue
            return rec, "keyword"
        # 条件都不满足时，取第一个带价候选
        for no, cond in candidates:
            rec = self.get(no)
            if rec:
                return rec, "keyword"
        return None, ""


price_service = PriceService()
