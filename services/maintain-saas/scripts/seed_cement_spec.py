# -*- coding: utf-8 -*-
"""水泥混凝土路面养护技术规范 JTJ 073.1-2001 全文入库脚本
1) 读取 data/水泥路面养护技术规范2001-提取.txt（docx 提取）
2) 清洗（封面/前言/目录噪音）
3) 按条款编号分块
4) 向量化入库 collection_cement_pavement_full

运行: QDRANT_MODE=server python scripts/seed_cement_spec.py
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
SRC = seed_file("水泥路面养护技术规范2001-提取.txt")
COLLECTION = "collection_cement_pavement_full"

NOISE_PATTERNS = [
    r"^中华人民共和国行业标准$",
    r"^公路水泥混凝土路面\s*养\s*护\s*技\s*术\s*规\s*范$",
    r"^Technical Specifications.*$",
    r"^JTJ\s*073\.?1?-?2001$",
    r"^主编部门.*$|^主编单位.*$|^参加单位.*$|^主要起草人.*$|^审\s*校.*$",
    r"^水泥混凝土路面技术委员会$",
    r"^批准部。.*$|^批准部门.*$",
    r"^实行日期.*$|^施行日期.*$",
    r"^人\s*民\s*交\s*通.*$|^交公路发.*$",
    r"^关于发布.*$|^现发布.*$|^该标准由.*$|^各省、自治区.*$|^请各单位.*$|^对本规范.*$|^我国幅员.*$|^为了适应.*$|^编写组.*$|^《公路水泥混凝土路面养护技术规范》.*$|^交通运输部.*$",
    r"^前\s*言$|^引\s*言$",
    r"^近年来.*$|^到2000.*$",
    r"^[一二三四五六七八九十\d]+\s*$",          # 孤立的页码/数字
    r"^[—\-0-9\s]{1,15}$",
]
# 章节标题：1  总则 / 1.0.1  条款 / 附录A
CHAPTER_RE = re.compile(r"^([一二三四五六七八九十]+|[0-9]+)\s{2,}[^0-9].*$|^(附录[ABC])\s")
CLAUSE_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){1,3}|附录[ABC])\s*(.*)$")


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
    """跳过封面/通知/前言，正文从 1.0.1 条款开始"""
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
        {"ref": f"cement-{i}", "source": "JTJ073.1-2001水泥路面养护规范.docx", "category": b["no"]}
        for i, b in enumerate(blocks)
    ]
    n = retrieval.upsert_documents(client, COLLECTION, docs, payloads)
    print(f"[4] 入库 {n} 条 -> {COLLECTION}")

    for q in ["水泥混凝土路面坑槽修补", "水泥路面裂缝维修", "水泥路面断板处理"]:
        hits = retrieval.search(client, COLLECTION, q, top_k=2, score_threshold=0.4)
        print(f"\n[smoke] {q}")
        for h in hits:
            print(f"  score={h['score']:.3f} [{h['payload'].get('category','')}] {h['text'][:60]}")


if __name__ == "__main__":
    main()
