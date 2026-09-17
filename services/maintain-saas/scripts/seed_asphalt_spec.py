# -*- coding: utf-8 -*-
"""公路沥青路面养护技术规范 JTG 5142-2019 全文入库脚本
1) 读取 data/沥青路面养护技术规范2019-提取.txt（docx 提取）
2) 清洗（封面/公告/前言/目录噪音）
3) 按条款编号分块
4) 向量化入库 collection_asphalt_spec_full

运行: QDRANT_MODE=server python scripts/seed_asphalt_spec.py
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
SRC = seed_file("沥青路面养护技术规范2019-提取.txt")
COLLECTION = "collection_asphalt_spec_full"

NOISE_PATTERNS = [
    r"^中华人民共和国行业标准$",
    r"^公路沥青路面养护技术规范$",
    r"^Technical Specifications.*$",
    r"^JTG\s*5142.?2019$",
    r"^主编单位.*$|^主编部门.*$|^参编单位.*$|^主要起草人.*$|^批准部门.*$|^实施日期.*$",
    r"^人\s*民\s*交\s*通.*$|^中华人民共和国交通运输部$",
    r"^公\s*告$|^第\d+号$",
    r"^交通运输部关于发布.*$|^现发布.*$|^《公路沥青路面养护技术规范》.*$|^请各有关单位.*$|^特此公告.*$",
    r"^2019年\d+月\d+日$",
    r"^前\s*言$",
    r"^根据交通运输部.*$|^本规范编制组.*$|^本规范由.*$|^本规范及其条文说明.*$",
    r"^\([0-9]\)(增加|分别|修订|将|明确|本规范).*$",
    r"^[一二三四五六七八九十\d]+\s*$",          # 孤立页码
    r"^[—\-0-9\s]{1,15}$",
    r"^\[.*\]$",
]
# 条款：1.0.1 / 4.2.1 / 附录A
CLAUSE_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){1,3}|附录[A-Z])\s*(.*)$")


def clean(raw: str) -> list[str]:
    lines = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        if any(re.match(p, s) for p in NOISE_PATTERNS):
            continue
        lines.append(s)
    return lines


def cut_front(lines):
    for i, l in enumerate(lines):
        if re.match(r"^1\.0\.1\s", l):
            return lines[i:]
    return lines


def split_clauses(lines: list[str]) -> list[dict]:
    blocks = []
    cur = None
    for line in lines:
        m = CLAUSE_RE.match(line)
        if m:
            if cur and len(cur["text"]) > 30:
                blocks.append(cur)
            cur = {"no": m.group(1), "title": m.group(2).strip(), "text": line}
        elif cur:
            if len(cur["text"]) < 900:
                cur["text"] += line
            else:
                blocks.append(cur)
                cur = {"no": cur["no"], "title": cur["title"], "text": line}
    if cur and len(cur["text"]) > 30:
        blocks.append(cur)
    return blocks


def main():
    print(f"[1] 读取: {SRC}")
    raw = SRC.read_text(encoding="utf-8")
    lines = clean(raw)
    lines = cut_front(lines)
    print(f"    清洗后行数: {len(lines)}")

    blocks = split_clauses(lines)
    print(f"[2] 分块: {len(blocks)} 块")
    total = sum(len(b["text"]) for b in blocks)
    print(f"    总字符: {total} 平均: {total // max(len(blocks), 1)}")
    for b in blocks[:3]:
        print(f"    [{b['no']}] {b['text'][:70]}")
    print("    ...")
    for b in blocks[-2:]:
        print(f"    [{b['no']}] {b['text'][:70]}")

    client = retrieval.get_client()
    try:
        client.delete_collection(COLLECTION)
        print(f"[3] 已清空 {COLLECTION}")
    except Exception:
        pass

    docs = [b["text"] for b in blocks]
    payloads = [
        {"ref": f"asphalt-{i}", "source": "JTG5142-2019沥青路面养护规范.docx", "category": b["no"]}
        for i, b in enumerate(blocks)
    ]
    n = retrieval.upsert_documents(client, COLLECTION, docs, payloads)
    print(f"[4] 入库 {n} 条 -> {COLLECTION}")

    for q in ["沥青路面坑槽修补", "沥青路面龟裂裂缝处治", "沥青路面预防性养护封层"]:
        hits = retrieval.search(client, COLLECTION, q, top_k=2, score_threshold=0.4)
        print(f"\n[smoke] {q}")
        for h in hits:
            print(f"  score={h['score']:.3f} [{h['payload'].get('category','')}] {h['text'][:60]}")


if __name__ == "__main__":
    main()
