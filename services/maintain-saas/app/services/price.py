# -*- coding: utf-8 -*-
"""细目清单价格服务：病害→细目映射 + 单位解析校验 + 金额计算
数据源：data/price_list.json（从《细目清单列表.xlsx》全量解析）

取价规则（由调用方执行）：租户历史价 > 细目标准价 > 无价提示
"""
import json
import re
from pathlib import Path

PRICE_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "price_list.json"

# ============================================================
# 病害→细目映射表（方案D：映射优先 + 关键词兜底）
# 结构：{ 病害关键词: [(细目编号, 条件dict), ...] }
#   条件: road_type=沥青/水泥（路面类型限定）；level=轻/中/重（等级限定，用于分档）
# 顺序即优先级：排前面的优先匹配
# ============================================================
DISEASE_MAP = {
    # 补丁类（2026-09 业务确认：挂价）。⚠️ 必须排在"裂缝"之前——_detect_disease 按插入顺序取
    # 第一个命中的键，否则"横向裂缝补丁"会被"裂缝"抢先匹配成改性沥青(8.9 元/m)
    "横向裂缝补丁": [("B202-2-2", {})],   # 开槽灌缝 10.75 元/m
    "纵向裂缝补丁": [("B202-2-2", {})],
    "块状补丁": [("B202-3-1", {})],        # 按面积：单层 123.5 元/m²
    "条状修补": [("B202-3-1", {})],
    "补丁": [("B202-3-1", {})],
    "修补": [("B202-3-1", {})],
    "龟裂": [("B202-2-1", {"road_type": "沥青"}), ("B201-4-1", {"road_type": "水泥"}), ("B202-2-2", {})],
    "坑槽": [
        ("B202-3-1", {"level": "轻"}), ("B202-3-2", {"level": "中"}),
        ("B202-3-3", {"level": "重"}), ("B202-3-1", {}),   # 无等级默认单层
    ],
    "坑洞": [
        ("B202-3-1", {"level": "轻"}), ("B202-3-2", {"level": "中"}),
        ("B202-3-3", {"level": "重"}), ("B202-3-1", {}),
    ],
    "裂缝": [("B202-2-1", {"road_type": "沥青"}), ("B201-4-1", {"road_type": "水泥"}), ("B202-2-2", {})],
    "灌缝": [("B202-2-2", {}), ("B202-2-1", {"road_type": "沥青"}), ("B201-4-1", {"road_type": "水泥"})],
    "封补": [("B201-3-1", {"road_type": "水泥"}), ("B303-1", {})],
    "沉陷": [("B201-7", {"road_type": "沥青"}), ("B104-1", {}), ("B202-7", {})],
    "车辙": [("B202-7", {}), ("B202-3-1", {})],   # 铣刨重铺无独立单价，兜底基层压浆/坑槽修补
    "松散": [("B202-2-1", {"road_type": "沥青"}), ("B201-3-1", {"road_type": "水泥"})],
    "麻面": [("B202-2-1", {"road_type": "沥青"}), ("B201-3-1", {"road_type": "水泥"})],
    "路肩": [("B201-10-1", {}), ("B203-2", {})],
    "标线": [("B504-1-1", {}), ("B504-1-2", {})],
    "护栏": [("B501-1-1-1", {}), ("B501-1-4-1", {})],
    "伸缩缝": [("B302-1-1", {}), ("B302-2-2", {}), ("B302-3", {})],
    "桥面": [("B301-1", {}), ("B301-3", {})],
    "排水": [("B103-8", {}), ("B204-1", {})],
    "边沟": [("B103-8", {}), ("B103-6-2", {})],
    "盲沟": [("B201-8", {}), ("B202-8", {})],
    "换填": [("B201-6", {}), ("B202-6", {})],
    "换板": [("B201-5-1", {}), ("B201-5-2", {}), ("B201-5-5", {})],
    "路面板": [("B201-5-1", {"road_type": "水泥"}), ("B201-5-2", {}), ("B201-5-5", {})],
    "面板": [("B201-5-1", {"road_type": "水泥"}), ("B201-5-2", {}), ("B201-5-5", {})],
    "混凝土板": [("B201-5-1", {}), ("B201-5-2", {}), ("B201-5-5", {})],
    "混凝土路面": [("B201-5-1", {"road_type": "水泥"}), ("B201-5-2", {})],
    "压浆": [("B201-7", {}), ("B202-7", {}), ("B104-1", {})],
    "桥涵": [("B303-1", {}), ("B306-2-1", {})],
    "绿化": [("B601-4-1", {}), ("B603-1", {})],
    "除雪": [("B902-1-3", {}), ("B902-1-2", {})],
    "防撞": [("B505-6", {}), ("B501-6-1-1", {}), ("B508-2", {})],
    "防撞墩": [("B505-6", {}), ("B508-2", {}), ("B506-2-4", {})],
    "标志": [("B503-1-1-1", {}), ("B503-2", {})],
    "标牌": [("B503-1-1-1", {}), ("B503-2", {})],
    "伸缩": [("B302-1-1", {}), ("B302-2-2", {})],
    "盖板": [("B901-3-1", {}), ("B901-3-2", {}), ("B901-4-1", {}), ("B901-4-2", {})],
    "路缘石": [("B901-1-6", {})],
    "急流槽": [("B103-6-2", {})],
    "蓄水池": [("B103-7", {})],
    "砌体": [("B102-2", {}), ("B102-3", {}), ("B102-4", {})],
    "浆砌": [("B102-2", {}), ("B102-3", {})],
    "骨架": [("B102-5", {})],
    "现浇混凝土": [("B102-7", {}), ("B103-5", {})],
    "护坡": [("B102-2", {}), ("B102-4", {})],
    "锥坡": [("B102-2", {}), ("B102-4", {})],
    "急流槽": [("B103-6-2", {})],
    "涵洞": [("B306-6-1", {}), ("B306-6-2", {})],
    "通道": [("B306-6-2", {}), ("B306-6-1", {})],
    "桥名牌": [("B306-3", {})],
    "泄水管": [("B306-2-1", {})],
    "止水带": [("B302-6-2", {})],
    "橡胶条": [("B302-3", {})],
    "环氧": [("B303-4-1", {}), ("B303-4-2", {})],
    "混凝土修补": [("B303-5", {}), ("B201-5-1", {})],
    "沉降缝": [("B303-3", {})],
    "防眩": [("B502-1-1", {}), ("B502-1-2", {}), ("B502-2", {})],
    "防眩板": [("B502-1-1", {}), ("B502-1-2", {})],
    "防眩网": [("B502-2", {})],
    "示警桩": [("B503-5-2", {})],
    "防撞桶": [("B503-6", {})],
    "轮廓标": [("B504-3-2", {}), ("B504-3-3", {})],
    "道钉": [("B504-2-2-1", {})],
    "突起路标": [("B504-2-2-1", {})],
    "隔离栅": [("B505-1", {}), ("B505-2", {}), ("B505-4", {})],
    "刺铁丝": [("B505-2", {})],
    "防落物网": [("B505-5", {})],
    "防撞墩": [("B505-6", {}), ("B508-2", {})],
    "声屏障": [("B508-4-1", {}), ("B508-4-8", {})],
    "减速带": [("B508-5", {})],
    "水码": [("B508-3-1", {})],
    "交通锥": [("B508-1", {})],
    "反光膜": [("B503-1-2-1", {}), ("B503-1-2-2", {})],
    "标志杆": [("B503-1-3", {})],
    "里程牌": [("B503-2", {})],
    "百米牌": [("B503-4", {})],
    "活动护栏": [("B501-5-2", {}), ("B501-5-3", {})],
    "端头": [("B501-1-6-1", {}), ("B501-1-6-3", {})],
    "防阻块": [("B501-1-4-1", {}), ("B501-1-4-2", {})],
    "立柱": [("B501-1-3-1", {}), ("B501-1-3-4", {})],
    "草皮": [("B601-4-1", {}), ("B601-4-2", {})],
    "乔木": [("B601-1-9", {})],
    "补植": [("B601-1-9", {}), ("B601-4-1", {})],
    "修剪": [("B603-1", {})],
    "砍伐": [("B602-1", {}), ("B902-3-4", {})],
    "融雪剂": [("B902-1-2", {})],
    "清障": [("B903-1", {}), ("B903-2", {}), ("B903-3", {})],
    "事故": [("B903-1", {}), ("B903-2", {}), ("B903-3", {})],
    "交通管制": [("B904-1", {}), ("B904-2", {}), ("B904-3", {})],
    "彩条布": [("B902-3-3", {})],
    "灭火": [("B902-4-1", {}), ("B902-4-2", {})],
    "装载机": [("B905-3-1", {})],
    "挖掘机": [("B905-3-5", {})],
    "吊车": [("B905-3-9", {})],
    "台班": [("B905-3-1", {}), ("B905-3-5", {}), ("B905-3-6", {})],
}

# 关键词兜底（映射表无命中时，按名称模糊匹配）
FALLBACK_KEYWORDS = [
    "坑槽", "裂缝", "灌缝", "标线", "护栏", "伸缩缝", "桥面", "压浆", "边沟",
    "盲沟", "路肩", "盖板", "砌体", "混凝土", "排水", "防眩", "标志", "隔离栅",
    "防撞", "绿化", "修剪", "清障", "除雪", "减速带", "声屏障",
]

# 业务确认为"单列病种、暂不挂细目单价"（2026-09）：即使名称里含"裂缝"等关键词，
# 也**不得**走兜底模糊匹配，必须明确返回"未匹配"（只出方案、不出金额）
# 注：补丁类已于 2026-09 业务确认挂价（见 DISEASE_MAP 顶部），故此处只保留块状裂缝
NO_PRICE_DISEASES = {"块状裂缝"}

# ============================================================
# 单位体系：归一化 + 解析
# ============================================================
UNIT_ALIAS = {
    "m": ["m", "米", "延米"], "m²": ["m²", "m2", "平方", "平米", "平方米", "㎡"],
    "m³": ["m³", "m3", "立方", "立方米"], "kg": ["kg", "千克", "公斤"],
    "t": ["t", "吨"], "个": ["个"], "块": ["块"], "根": ["根"], "套": ["套"],
    "条": ["条"], "处": ["处"], "宗": ["宗"], "天": ["天"], "株": ["株"],
    "km": ["km", "公里", "公里次"], "台班": ["台班"], "km·次": ["km·次", "公里次", "公里.次"],
}
# 反查：别名 → 标准单位
_ALIAS_TO_UNIT = {}
for std, aliases in UNIT_ALIAS.items():
    for a in aliases:
        _ALIAS_TO_UNIT[a] = std


def _normalize_unit(u: str) -> str:
    """把细目单位（如 '立方米(m³)' 'm²' 'km·次'）归一化为标准单位"""
    if not u:
        return ""
    s = u.strip()
    # 直接命中别名表
    if s in _ALIAS_TO_UNIT:
        return _ALIAS_TO_UNIT[s]
    # 提取括号内单位，如 立方米(m³) -> m³
    import re as _re
    m = _re.search(r"[（(]([^）)]+)[）)]", s)
    if m:
        inner = m.group(1).strip()
        if inner in _ALIAS_TO_UNIT:
            return _ALIAS_TO_UNIT[inner]
    return s

# query 中提取 数量+单位 的正则
QTY_UNIT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(平米|平方米|m²|m2|㎡|平方|立方|立方米|m³|m3|米|延米|m|公里|km|吨|t|千克|公斤|kg|个|块|根|套|条|处|宗|天|株|台班)"
)

# 病害等级提取
LEVEL_RE = re.compile(r"(轻|中|重)\s*(?:度|级)?")

# 路面类型提取
ROADTYPE_RE = re.compile(r"(沥青|水泥|混凝土|砼)")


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
        """从 query 解析病害/数量/单位/等级，匹配细目并计算金额
        返回: {"matched": bool, "item_no", "item_name", "unit_price", "unit",
               "total", "detail", "reason"}
        """
        # 1. 解析 query
        q = query.strip()
        disease = self._detect_disease(q)
        level = self._detect_level(q)
        road_type = self._detect_road_type(q)
        qty, qty_unit = self._extract_qty_unit(q)

        # 数量：优先入参，其次 query 解析
        if quantity is not None:
            qty = quantity
        if unit_hint:
            qty_unit = unit_hint

        if qty is None:
            return {"matched": False, "reason": "未识别到数量/面积，请补充如'面积约40平米'"}

        # 2. 匹配细目（映射表优先，含条件过滤）
        item = self._match_item(disease, level, road_type, query=q)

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
        return {
            "matched": True,
            "item_no": item["no"], "item_name": item["name"],
            "unit_price": item["price"], "unit": item["unit"],
            "quantity": qty, "total": total,
            "detail": f"{item['no']} {item['name']}，单价{item['price']}元/{item['unit']} × {qty}{item['unit']}",
            "chapter": item["chapter"],
        }

    # ---- 内部工具 ----
    def _detect_disease(self, q: str) -> str:
        for kw in DISEASE_MAP:
            if kw in q:
                return kw
        return ""

    def _detect_level(self, q: str) -> str:
        m = LEVEL_RE.search(q)
        return m.group(1) if m else ""

    def _detect_road_type(self, q: str) -> str:
        m = ROADTYPE_RE.search(q)
        if not m:
            return ""
        v = m.group(1)
        if v in ("混凝土", "砼"):
            return "水泥"
        return v

    def _extract_qty_unit(self, q: str):
        m = QTY_UNIT_RE.search(q)
        if m:
            return float(m.group(1)), m.group(2)
        return None, ""

    def _match_item(self, disease: str, level: str, road_type: str, query: str = "") -> dict | None:
        """映射表匹配：按条件过滤，返回第一个符合的带价细目
        query 用于兜底搜索（在完整提问里搜细目关键词）
        """
        candidates = DISEASE_MAP.get(disease, [])
        if not candidates:
            # 关键词兜底：在完整 query 中搜（而非空 disease）
            search_src = query or disease
            for kw in FALLBACK_KEYWORDS:
                if kw in search_src:
                    hits = self.search_by_name(kw, limit=3)
                    if hits:
                        return hits[0]
            # 全名兜底：把 query 里的病害词直接搜细目名
            if search_src:
                hits = self.search_by_name(search_src[:10], limit=3)
                if hits:
                    return hits[0]
            return None

        for no, cond in candidates:
            rec = self.get(no)
            if not rec:
                continue
            # 条件过滤
            if cond.get("road_type") and road_type and cond["road_type"] != road_type:
                continue
            if cond.get("level") and level and cond["level"] != level:
                continue
            return rec
        # 条件都不满足时，取第一个带价候选
        for no, cond in candidates:
            rec = self.get(no)
            if rec:
                return rec
        return None


price_service = PriceService()
