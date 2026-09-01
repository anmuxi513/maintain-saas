# -*- coding: utf-8 -*-
"""完整读取细目清单 Excel：所有 sheet、所有行列、合并单元格、格式信息"""
import sys
import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

path = r"C:\Users\cc\Desktop\CC\养护管理模型\local\data\细目清单列表.xlsx"
wb = openpyxl.load_workbook(path, data_only=True)

print(f"文件: {path}")
print(f"Sheet 列表: {wb.sheetnames}")
print(f"Sheet 数量: {len(wb.sheetnames)}")
print("=" * 80)

for sheet_name in wb.sheetnames:
    ws = wb[sheet_name]
    print(f"\n########## Sheet: [{sheet_name}] ##########")
    print(f"维度: {ws.dimensions} | 最大行: {ws.max_row} | 最大列: {ws.max_column}")
    print(f"合并单元格: {list(ws.merged_cells.ranges) if ws.merged_cells.ranges else '无'}")

    # 打印所有行内容
    for row_idx, row in enumerate(ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=ws.max_column), start=1):
        cells = []
        for cell in row:
            v = cell.value
            if v is None:
                cells.append("")
            else:
                cells.append(str(v).replace("\n", "⏎"))
        # 只打印有内容的行
        if any(c != "" for c in cells):
            print(f"行{row_idx}: {' | '.join(cells)}")
    print("-" * 80)
