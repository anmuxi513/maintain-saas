# -*- coding: utf-8 -*-
"""CJJ 36-2016 城镇道路养护技术规范 全文入库脚本（复用 JTG5310 模式）
1) 读取 data/CJJ36-2016城镇道路养护技术规范.txt（PDF 提取文本）
2) 清洗噪音（页眉/封面/目录噪音）
3) 按条款编号分块（每条含条款号，语义完整）
4) 向量化入库 collection_cjj36_full
运行: QDRANT_MODE=server python scripts/seed_cjj36.py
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
SRC = seed_file("CJJ36-2016城镇道路养护技术规范.txt")
COLLECTION = "collection_cjj36_full"

# 噪音行（封面/公告/目录/英文目录/空行）
NOISE_PATTERNS = [
    r"^===== 第 \d+ 页 =====$",
    r"^中华人民共和国行业标准$",
    r"^Technical code.*$",
    r"^城镇道路养护技术规范$",
    r"^CJJ 36.*$",
    r"^36 - 2016.*$",
    r"^中国建筑工业出版社$",
    r"^北京$",
    r"^住房和城乡建设部.*$",
    r"^公告$",
    r"^第\d+号$",
    r"^现批准.*$",
    r"^2017 年 5 月$|^2017 年5 月$|^2016 年11 月$|^15 日$|^1 日起实施.*$",
    r"^年$|^月$|^日$",
    r"^[—\-0-9\s]{1,20}$",
    # 目录页行（含"……页码"或英文目录）
    r"^.*[…·]{3,}.*\d+$",
    r"^[A-Z][a-z]+ (Asphalt|Roadway|General|Concrete|Pavement|Subbase|Curb|Roadbed|Shoulders).*$",
    r"^[0-9]+(\.\d+)*\s+[A-Za-z].*$",
    r"^General$|^Terms$|^Symbols$",
]

# 条款号：正文规范条款（3.0.1 起），或 附录X
CLAUSE_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){1,3}|附录[A-F])\s*([^\d].*)$")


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


def cut_front(lines: list[str]) -> list[str]:
    """跳过封面/公告/目录（正文从 3.0.1 条款开始）"""
    for i, l in enumerate(lines):
        if re.match(r"^3\.0\.1\s", l):
            return lines[i:]
    return lines


def split_clauses(lines: list[str]) -> list[dict]:
    """按条款号开头切块；同一条款内累积；无编号行并入上一块（正文续行）"""
    blocks = []
    cur = None
    for line in lines:
        m = CLAUSE_RE.match(line)
        if m:
            if cur and len(cur["text"]) > 30:
                blocks.append(cur)
            cur = {"no": m.group(1), "title": m.group(2).strip(), "text": line}
        elif cur:
            # 续行：累计（超长块封顶，避免单条过大）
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
    lines = cut_front(lines)   # 去掉封面/公告/目录
    print(f"    清洗后行数: {len(lines)}")

    blocks = split_clauses(lines)
    print(f"[2] 分块: {len(blocks)} 块")
    total_chars = sum(len(b["text"]) for b in blocks)
    print(f"    总字符: {total_chars} | 平均每块: {total_chars // max(len(blocks), 1)} 字符")
    print("    样例块:")
    for b in blocks[:3]:
        print(f"      [{b['no']}] {b['text'][:80]}")
    print("    末块:")
    for b in blocks[-2:]:
        print(f"      [{b['no']}] {b['text'][:80]}")

    client = retrieval.get_client()
    try:
        client.delete_collection(COLLECTION)
        print(f"[3] 已清空 {COLLECTION}")
    except Exception:
        pass

    docs = [b["text"] for b in blocks]
    payloads = [
        {"ref": f"cjj36-{i}", "source": "CJJ36-2016.pdf", "category": f"{b['no']} {b['title'][:20]}"}
        for i, b in enumerate(blocks)
    ]
    n = retrieval.upsert_documents(client, COLLECTION, docs, payloads)
    print(f"[4] 入库 {n} 条 -> {COLLECTION}")

    # 冒烟
    for q in ["沥青路面龟裂怎么养护", "水泥混凝土路面坑槽修补", "城镇道路养护对策"]:
        hits = retrieval.search(client, COLLECTION, q, top_k=2, score_threshold=0.4)
        print(f"\n[smoke] {q}")
        for h in hits:
            print(f"  score={h['score']:.3f} [{h['payload'].get('category','')}] {h['text'][:60]}")


if __name__ == "__main__":
    main()
