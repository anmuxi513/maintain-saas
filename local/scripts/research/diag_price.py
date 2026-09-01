# -*- coding: utf-8 -*-
"""诊断：价格列的实际类型"""
import sys
import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

path = r"C:\Users\cc\Desktop\CC\养护管理模型\local\data\细目清单列表.xlsx"
wb = openpyxl.load_workbook(path, data_only=True)
ws = wb.active

# 看第 5 行（B101-1 平整土路肩 0.00）和 6 行（B101-2 土石方清理 54.80）
for r in [5, 6, 44, 45, 46, 47, 48]:
    vals = [ws.cell(row=r, column=c).value for c in range(1, 8)]
    print(f"行{r}: {vals}")
    print(f"   单价单元格类型: {type(vals[6])} | repr={vals[6]!r}")

print("\n--- 不带 data_only 试一次 ---")
wb2 = openpyxl.load_workbook(path, data_only=False)
ws2 = wb2.active
for r in [5, 6, 45]:
    vals = [ws2.cell(row=r, column=c).value for c in range(1, 8)]
    print(f"行{r} (data_only=False): {vals}")
