# -*- coding: utf-8 -*-
"""种子数据入库脚本：
1) 通用知识库：解析种子数据 markdown 按章节分块 -> bge-m3 向量化 -> collection_general_maintain
   - 默认使用 JTG/T 5310-2026 规范版种子数据（通用知识库种子数据-JTG5310版.md）
   - 可传参 --file 指定其他种子文件；--replace 清空后重建
2) 租户案例库：模拟 4 条租户台账案例 -> collection_tenant_1
运行: python scripts/seed_knowledge.py [--file 路径] [--replace]
"""
import sys
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config
from app.services import retrieval

# 默认种子文件：JTG5310 规范版（兼容生产 /opt/maintain/data/ 与仓库 <工作区>/data/）
sys.path.insert(0, str(Path(__file__).resolve().parent))   # 同目录工具模块（兼容任意调用方式）
from _seed_paths import seed_file  # noqa: E402
DEFAULT_SEED = seed_file("通用知识库种子数据-JTG5310版.md")


def parse_markdown_sections(path: Path) -> list[dict]:
    """按 '##' 与 '###' 标题解析 markdown 为独立文档块"""
    text = path.read_text(encoding="utf-8")
    blocks = []
    current_h2 = None
    current = []
    for line in text.splitlines():
        if line.startswith("## "):
            if current_h2 and current:
                blocks.append({"title": f"{current_h2} | {current[0]}", "text": "\n".join(current)})
            current_h2 = line[3:].strip()
            current = []
        elif line.startswith("### "):
            if current_h2 and current:
                blocks.append({"title": f"{current_h2} | {current[0]}", "text": "\n".join(current)})
            current = [line[4:].strip()]
        elif line.strip() and not line.startswith(">"):
            current.append(line.strip())
    if current_h2 and current:
        blocks.append({"title": f"{current_h2} | {current[0]}", "text": "\n".join(current)})
    return blocks


def seed_general(replace: bool = False, seed_file: Path | None = None):
    client = retrieval.get_client()
    src = seed_file or DEFAULT_SEED
    if not src.exists():
        raise FileNotFoundError(f"种子文件不存在: {src}")
    if replace:
        # 清空通用库后重建（删除全部点）
        try:
            client.delete_collection(config.GENERAL_COLLECTION)
            print(f"[seed] 已清空旧集合 {config.GENERAL_COLLECTION}")
        except Exception:
            pass
    docs = parse_markdown_sections(src)
    payloads = [
        {"ref": f"general-{i}", "source": src.name, "category": d["title"]}
        for i, d in enumerate(docs)
    ]
    n = retrieval.upsert_documents(client, config.GENERAL_COLLECTION, [d["text"] for d in docs], payloads)
    print(f"[seed] 通用知识库入库 {n} 条（{config.GENERAL_COLLECTION}）来源: {src.name}")
    return client


def seed_tenant(client, tenant_id=1):
    cases = [
        {
            "项目A-2024": "沥青路面龟裂(轻)，面积120m²，处置方式：裂缝灌缝+封层，单价8元/m²，总价960元，备注：夏季施工",
        },
        {
            "项目B-2023": "水泥路面坑槽(中)，面积35m²，处置方式：局部换板，单价180元/m²，总价6300元，备注：含交通疏导",
        },
        {
            "项目C-2024": "沥青路面沉陷(重)，面积200m²，处置方式：铣刨重铺，单价95元/m²，总价19000元，备注：含基层处理",
        },
        {
            "项目D-2025": "沥青路面龟裂(中)，面积85m²，处置方式：开槽灌缝+薄层罩面，单价22元/m²，总价1870元，备注：夜间施工",
        },
    ]
    docs = []
    payloads = []
    for i, case in enumerate(cases):
        for proj, text in case.items():
            docs.append(text)
            payloads.append({"ref": f"tenant{tenant_id}-{i}", "project": proj, "tenant_id": tenant_id})
    collection = f"collection_tenant_{tenant_id}"
    n = retrieval.upsert_documents(client, collection, docs, payloads)
    print(f"[seed] 租户{tenant_id}案例库入库 {n} 条（{collection}）")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="种子数据入库")
    parser.add_argument("--file", type=str, default=None, help="种子文件路径（默认 JTG5310 版）")
    parser.add_argument("--replace", action="store_true", help="清空通用库后重建")
    args = parser.parse_args()

    seed_file = Path(args.file) if args.file else None
    client = seed_general(replace=args.replace, seed_file=seed_file)
    seed_tenant(client, tenant_id=1)
    # 检索冒烟测试
    for q in ["一级公路沥青路面轻度龟裂如何预防养护", "水泥路面坑槽修复对策"]:
        hits = retrieval.search(client, config.GENERAL_COLLECTION, q, top_k=2)
        print(f"\n[smoke] 查询: {q}")
        for h in hits:
            print(f"  score={h['score']:.3f} {h['text'][:60]}")
