# -*- coding: utf-8 -*-
"""生成 Excel 台账导入模板（含示例数据）
运行: python scripts/make_excel_template.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

COLUMNS = [
    "项目名称", "年份", "路面类型", "病害类型", "病害等级",
    "面积(m²)", "养护方案", "施工工序", "单价(元/m²)", "总价(元)", "备注",
]

SAMPLE_ROWS = [
    ["市政道路A标段", 2024, "沥青", "龟裂", "轻", 120, "裂缝灌缝+封层", "清理缝内杂物→灌缝胶填充→表面封层", 8, 960, "夏季施工"],
    ["市政道路B标段", 2023, "水泥", "坑槽", "中", 35, "局部换板", "切割旧板→清理基层→浇筑新板→养护", 180, 6300, "含交通疏导"],
    ["市政道路C标段", 2024, "沥青", "沉陷", "重", 200, "铣刨重铺", "铣刨面层→基层处理→摊铺新料→压实", 95, 19000, "含基层处理"],
    ["市政道路D标段", 2025, "沥青", "龟裂", "中", 85, "开槽灌缝+薄层罩面", "开槽扩缝→灌缝→铺薄层罩面", 22, 1870, "夜间施工"],
]


def make_template(path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "养护台账"

    # 表头
    header_fill = PatternFill("solid", fgColor="C7654E")
    header_font = Font(bold=True, color="FFFFFF")
    for col, name in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=col, value=name)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # 示例数据
    for r, row in enumerate(SAMPLE_ROWS, start=2):
        for c, val in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=val)

    # 列宽
    widths = [18, 8, 10, 10, 10, 10, 22, 40, 12, 12, 18]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + i)].width = w

    ws.freeze_panes = "A2"
    wb.save(path)
    print(f"[template] 已生成模板: {path}")
    print(f"          列: {', '.join(COLUMNS)}")
    print(f"          示例数据: {len(SAMPLE_ROWS)} 行")


if __name__ == "__main__":
    # 模板作为静态资源随代码发布：app/static/templates/
    out = Path(__file__).resolve().parent.parent / "app" / "static" / "templates" / "台账导入模板.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    make_template(out)
