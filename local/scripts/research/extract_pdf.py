# -*- coding: utf-8 -*-
"""提取 PDF 全文并保存为 txt"""
import sys
import pymupdf  # 新版 API

pdf_path = r"C:\Users\cc\Desktop\CC\养护管理模型\local\docs\specs\JTG_T 5310-2026公路养护决策技术规范.pdf"
out_path = r"C:\Users\cc\Desktop\CC\养护管理模型\local\scripts\research\JTG_T_5310-2026.txt"

doc = pymupdf.open(pdf_path)
print(f"页数: {doc.page_count}")

all_text = []
for i, page in enumerate(doc):
    text = page.get_text("text")
    all_text.append(f"\n===== 第 {i + 1} 页 =====\n{text}")

full = "".join(all_text)
with open(out_path, "w", encoding="utf-8") as f:
    f.write(full)

print(f"总字符: {len(full)}")
print(f"已保存: {out_path}")

# 打印前 60 行概览
lines = full.splitlines()
print("\n=== 前 60 行内容概览 ===")
for line in lines[:60]:
    if line.strip():
        print(line[:100])
