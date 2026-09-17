# -*- coding: utf-8 -*-
"""JTG/T 5310-2026 规范全文分块入库脚本
1) 读取 data/JTG_T_5310-2026.txt（PDF 提取文本）
2) 清洗（去水印/页码/页眉噪音）
3) 按章节标题分块（每块语义完整）
4) 向量化入库 collection_jtg5310_full

运行: QDRANT_MODE=server python scripts/seed_jtg5310_full.py
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config
from app.services import retrieval

# 种子路径：兼容生产布局（/opt/maintain/data/）与仓库布局（<工作区>/data/）
sys.path.insert(0, str(Path(__file__).resolve().parent))   # 同目录工具模块（兼容任意调用方式）
from _seed_paths import seed_file  # noqa: E402
SRC = seed_file("JTG_T_5310-2026.txt")
COLLECTION = "collection_jtg5310_full"

# 需要清洗的噪音行（水印/页眉/页码）
NOISE_PATTERNS = [
    r"^交通运输部信息公开$",
    r"^浏览专用$",
    r"^===== 第 \d+ 页 =====$",
    r"^公路养护决策技术规范\(JTG/ T 5310—2026\)$",
    r"^[—\-0-9\s]{1,20}$",          # 纯页码/分隔线
    r"^条文说明$",
]

# 章节标题正则：如 "5　公路养护需求" / "5.1　一般规定" / "附录B　"
SECTION_RE = re.compile(r"^(附录[A-E]|\d+(?:\.\d+)?)\s*[　 ]")


def clean_text(raw: str) -> list[str]:
    """清洗并返回行列表"""
    lines = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        if any(re.match(p, s) for p in NOISE_PATTERNS):
            continue
        lines.append(s)
    return lines


def split_sections(lines: list[str]) -> list[dict]:
    """按章节标题分块"""
    blocks = []
    current_title = "前言"
    current = []

    def flush():
        if current:
            text = "\n".join(current)
            if len(text) > 30:  # 忽略过短碎片
                blocks.append({"title": current_title, "text": text})

    for line in lines:
        m = SECTION_RE.match(line)
        if m:
            flush()
            current_title = line
            current = []
        else:
            current.append(line)
    flush()
    return blocks


def main():
    print(f"[1] 读取: {SRC}")
    raw = SRC.read_text(encoding="utf-8")
    lines = clean_text(raw)
    print(f"    清洗后行数: {len(lines)}")

    blocks = split_sections(lines)
    print(f"[2] 分块: {len(blocks)} 块")
    total_chars = sum(len(b["text"]) for b in blocks)
    print(f"    总字符: {total_chars} | 平均每块: {total_chars // max(len(blocks), 1)} 字符")

    client = retrieval.get_client()
    # 清空重建
    try:
        client.delete_collection(COLLECTION)
        print(f"[3] 已清空 {COLLECTION}")
    except Exception:
        pass

    docs = [b["text"] for b in blocks]
    payloads = [
        {"ref": f"jtg5310-{i}", "source": "JTG_T_5310-2026.pdf", "category": b["title"]}
        for i, b in enumerate(blocks)
    ]
    n = retrieval.upsert_documents(client, COLLECTION, docs, payloads)
    print(f"[4] 入库 {n} 条 -> {COLLECTION}")

    # 冒烟测试
    for q in ["养护决策目标怎么确定", "使用性能预测方法", "沥青路面预防养护阈值"]:
        hits = retrieval.search(client, COLLECTION, q, top_k=1, score_threshold=0.5)
        print(f"\n[smoke] {q}")
        for h in hits:
            print(f"  score={h['score']:.3f} [{h['payload'].get('category','')}] {h['text'][:50]}")


if __name__ == "__main__":
    main()
