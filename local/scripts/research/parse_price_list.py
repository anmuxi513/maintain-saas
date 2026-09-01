# -*- coding: utf-8 -*-
"""全量解析《细目清单列表.xlsx》→ 结构化 JSON + Markdown
保留：章节（章节号/名称/编码）、细目层级（编号/名称/单位/单价）
输出：
  maintain-saas/data/price_list.json        结构化数据（程序用）
  maintain-saas/data/细目清单数据.md         知识库入库用（RAG 检索）
"""
import json
import sys
from pathlib import Path

import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SRC = Path(r"C:\Users\cc\Desktop\CC\养护管理模型\local\data\细目清单列表.xlsx")
OUT_JSON = Path(r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\data\price_list.json")
OUT_MD = Path(r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\data\细目清单数据.md")

wb = openpyxl.load_workbook(SRC, data_only=True)
ws = wb.active

# ---- 解析 ----
chapters = []          # [{no, name, code, items: [{no, name, unit, price, children:[...]}]}]
current_chapter = None
item_stack = []        # 维护多级父子关系

PRICE_ITEMS = 0
ZERO_PRICE = 0


def _to_price(v):
    """价格列可能是数值或字符串（'54.80' / '0.00' / ''），统一转 float；空/无效返回 None"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None

for row in ws.iter_rows(min_row=3, max_row=ws.max_row, max_col=7, values_only=True):
    chap_no, chap_name, chap_code, item_no, item_name, unit, price = row

    # 章节行
    if chap_no and chap_name:
        current_chapter = {"no": chap_no, "name": chap_name, "code": chap_code, "items": []}
        chapters.append(current_chapter)
        item_stack = []
        continue

    # 细目行（有细目编号才算）
    if item_no and item_name:
        # 层级深度 = 编号中 "-" 的数量（B101=0, B101-1=1, B101-1-1=2）
        depth = item_no.count("-")
        node = {
            "no": item_no,
            "name": item_name,
            "unit": unit if unit else "",
            "price": _to_price(price),
            "children": [],
        }
        if node["price"] is not None:
            PRICE_ITEMS += 1
            if node["price"] == 0:
                ZERO_PRICE += 1

        # 挂到正确的父节点
        if current_chapter is not None:
            if depth == 0:
                current_chapter["items"].append(node)
                item_stack = [node]
            else:
                # 找最近的 depth-1 父节点
                while item_stack and item_stack[-1]["no"].count("-") >= depth:
                    item_stack.pop()
                if item_stack:
                    item_stack[-1]["children"].append(node)
                else:
                    current_chapter["items"].append(node)
                item_stack.append(node)

# ---- 统计 ----
def count_items(ch):
    n = len(ch["items"])
    for it in ch["items"]:
        n += count_children(it)
    return n

def count_children(node):
    n = len(node["children"])
    for c in node["children"]:
        n += count_children(c)
    return n

total_items = sum(count_items(c) for c in chapters)

print(f"章节数: {len(chapters)}")
print(f"细目总条数（含子级）: {total_items}")
print(f"带单价条数: {PRICE_ITEMS} | 单价为0: {ZERO_PRICE}")

# ---- 保存 JSON ----
OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
with open(OUT_JSON, "w", encoding="utf-8") as f:
    json.dump({"chapters": chapters, "stats": {
        "chapters": len(chapters),
        "items": total_items,
        "priced": PRICE_ITEMS,
        "zero_price": ZERO_PRICE,
    }}, f, ensure_ascii=False, indent=2)
print(f"JSON 已保存: {OUT_JSON}")

# ---- 生成 Markdown（知识库用） ----
def node_md(node, depth):
    """细目节点转 markdown 行，带单价的是叶子"""
    indent = "  " * min(depth, 4)
    if node["children"]:
        lines = [f"{indent}- **{node['no']} {node['name']}**"]
        for c in node["children"]:
            lines.append(node_md(c, depth + 1))
        return "\n".join(lines)
    price_txt = f"{node['price']:.2f} 元/{node['unit']}" if node["price"] is not None else "（无单价）"
    return f"{indent}- {node['no']} {node['name']}：{price_txt}"

md_lines = ["# 合同台账细目清单（全量）", "",
            "> 来源：细目清单列表.xlsx | 用途：预估维修金额的标准单价来源", ""]
for ch in chapters:
    md_lines.append(f"## {ch['no']} {ch['name']}（{ch['code']}）")
    md_lines.append("")
    for it in ch["items"]:
        md_lines.append(node_md(it, 1))
    md_lines.append("")

md_text = "\n".join(md_lines)
with open(OUT_MD, "w", encoding="utf-8") as f:
    f.write(md_text)
print(f"Markdown 已保存: {OUT_MD} ({len(md_text)} 字符)")
