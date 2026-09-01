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
    "车辙": [("B201-11", {}), ("B202-7", {})],   # 铣刨无价，兜底压浆
    "松散": [("B202-2-1", {"road_type": "沥青"}), ("B201-3-1", {"road_type": "水泥"})],
    "麻面": [("B202-2-1", {"road_type": "沥青"}), ("B201-3-1", {"road_type": "水泥"})],
    "路肩": [("B101-1", {}), ("B203-2", {})],
    "标线": [("B504-1-1", {}), ("B504-1-2", {})],
    "护栏": [("B501-1-1-1", {}), ("B501-1-4-1", {})],
    "伸缩缝": [("B302-1-1", {}), ("B302-2-2", {}), ("B302-3", {})],
    "桥面": [("B301-1", {}), ("B301-3", {})],
    "排水": [("B103-8", {}), ("B204-1", {})],
    "边沟": [("B103-8", {}), ("B103-6-2", {})],
    "盲沟": [("B201-8", {}), ("B202-8", {})],
    "换填": [("B201-6", {}), ("B202-6", {})],
    "压浆": [("B201-7", {}), ("B202-7", {}), ("B104-1", {})],
    "桥涵": [("B303-1", {}), ("B306-2-1", {})],
    "绿化": [("B601-4-1", {}), ("B603-1", {})],
    "除雪": [("B902-1-3", {}), ("B902-1-2", {})],
    "防撞": [("B501-6-1-1", {}), ("B508-2", {})],
    "标志": [("B503-1-1-1", {}), ("B503-2", {})],
    "标牌": [("B503-1-1-1", {}), ("B503-2", {})],
    "伸缩": [("B302-1-1", {}), ("B302-2-2", {})],
    "盖板": [("B901-3-1", {}), ("B901-3-2", {})],
    "路缘石": [("B901-1-6", {})],
}

# 关键词兜底（映射表无命中时，按名称模糊匹配）
FALLBACK_KEYWORDS = ["坑槽", "裂缝", "灌缝", "标线", "护栏", "伸缩缝", "桥面", "压浆", "边沟", "盲沟", "路肩", "盖板"]

# ============================================================
# 单位体系：归一化 + 解析
# ============================================================
UNIT_ALIAS = {
    "m": ["m", "米", "延米"], "m²": ["m²", "m2", "平方", "平米", "平方米", "㎡"],
    "m³": ["m³", "m3", "立方", "立方米"], "kg": ["kg", "千克", "公斤"],
    "t": ["t", "吨"], "个": ["个"], "块": ["块"], "根": ["根"], "套": ["套"],
    "条": ["条"], "处": ["处"], "宗": ["宗"], "天": ["天"], "株": ["株"],
    "km": ["km", "公里"], "台班": ["台班"], "km·次": ["km·次", "公里次"],
}
# 反查：别名 → 标准单位
_ALIAS_TO_UNIT = {}
for std, aliases in UNIT_ALIAS.items():
    for a in aliases:
        _ALIAS_TO_UNIT[a] = std

# query 中提取 数量+单位 的正则
QTY_UNIT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(平米|平方米|m²|m2|㎡|平方|立方|立方米|m³|m3|米|延米|m|公里|km|吨|t|千克|公斤|kg|个|块|根|套|条|处|宗|天|株|台班)"
)

# 病害等级提取
LEVEL_RE = re.compile(r"(轻|中|重)\s*(?:度|级)?")

# 路面类型提取
ROADTYPE_RE = re.compile(r"(沥青|水泥|混凝土|砼)")


class PriceService:
    def __init__(self):
        self.items = []       # 平铺所有带价细目
        self.by_no = {}
        self._load()

    def _load(self):
        if not PRICE_FILE.exists():
            raise FileNotFoundError(f"细目清单文件不存在: {PRICE_FILE}")
        data = json.loads(PRICE_FILE.read_text(encoding="utf-8"))
        for ch in data.get("chapters", []):
            self._flatten(ch.get("items", []), ch)

    def _flatten(self, items, ch):
        for it in items:
            if it.get("price") is not None and it["price"] != 0:
                rec = {
                    "no": it["no"], "name": it["name"], "unit": it.get("unit", ""),
                    "price": it["price"], "chapter": f"{ch.get('no','')} {ch.get('name','')}",
                }
                self.items.append(rec)
                self.by_no[it["no"]] = rec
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
        item = self._match_item(disease, level, road_type)

        # 3. 单位校验
        if item and qty_unit:
            std_qty_unit = _ALIAS_TO_UNIT.get(qty_unit, qty_unit)
            if std_qty_unit != item["unit"] and item["unit"] not in UNIT_ALIAS.get(std_qty_unit, []):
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

    def _match_item(self, disease: str, level: str, road_type: str) -> dict | None:
        """映射表匹配：按条件过滤，返回第一个符合的带价细目"""
        candidates = DISEASE_MAP.get(disease, [])
        if not candidates:
            # 关键词兜底
            for kw in FALLBACK_KEYWORDS:
                if kw in disease or (disease and kw in disease):
                    hits = self.search_by_name(kw, limit=3)
                    if hits:
                        return hits[0]
            # 全名兜底
            if disease:
                hits = self.search_by_name(disease, limit=3)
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
