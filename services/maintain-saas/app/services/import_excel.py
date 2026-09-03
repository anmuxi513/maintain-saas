# -*- coding: utf-8 -*-
"""Excel 台账导入服务：读取 → 清洗校验 → Markdown 案例块 → 向量化 → 入库"""
import uuid
from io import BytesIO

import pandas as pd

from app import config
from app.services import disease_map
from app.services import embed
from app.services import retrieval

# 期望列（可含别名）
COLUMN_MAP = {
    "项目名称": "project",
    "年份": "year",
    "路面类型": "road_type",
    "病害类型": "disease_type",
    "病害等级": "disease_level",
    "面积(m²)": "area",
    "养护方案": "treatment",
    "施工工序": "process",
    "单价(元/m²)": "unit_price",
    "总价(元)": "total_price",
    "备注": "remark",
}
ALIASES = {
    "面积": "面积(m²)", "面积m²": "面积(m²)", "面积（m²）": "面积(m²)",
    "单价": "单价(元/m²)", "总价": "总价(元)", "方案": "养护方案",
    "施工工艺": "施工工序", "病害": "病害类型", "等级": "病害等级",
}


def _norm_col(name: str) -> str:
    name = str(name).strip()
    return ALIASES.get(name, name)


def build_case_markdown(row: dict) -> str:
    """一行台账 → Markdown 案例块"""
    return (
        f"## 养护案例\n"
        f"- 项目：{row.get('project', '')}（{row.get('year', '')}）\n"
        f"- 路面类型：{row.get('road_type', '')}\n"
        f"- 病害：{row.get('disease_type', '')}（{row.get('disease_level', '')}）\n"
        f"- 面积：{row.get('area', '')} m²\n"
        f"- 养护方案：{row.get('treatment', '')}\n"
        f"- 施工工序：{row.get('process', '')}\n"
        f"- 单价：{row.get('unit_price', '')} 元/m²，总价：{row.get('total_price', '')} 元\n"
        f"- 备注：{row.get('remark', '')}"
    )


def import_excel(file_bytes: bytes, tenant_id: int | str, filename: str = "upload.xlsx") -> dict:
    """导入 Excel：返回 {success_rows, failed_rows, errors, total}"""
    try:
        df = pd.read_excel(BytesIO(file_bytes))
    except Exception as e:
        return {"success_rows": 0, "failed_rows": 0, "errors": [f"Excel 解析失败: {e}"], "total": 0}

    # 列名标准化
    df.columns = [_norm_col(c) for c in df.columns]
    missing = [c for c in COLUMN_MAP if c not in df.columns]
    if missing:
        return {"success_rows": 0, "failed_rows": 0, "errors": [f"缺少列: {', '.join(missing)}"], "total": 0}

    # 清洗 + 转 Markdown
    docs, payloads, errors = [], [], []
    for idx, row in df.iterrows():
        try:
            r = {k: ("" if pd.isna(row[c]) else row[c]) for c, k in COLUMN_MAP.items()}
            if not str(r.get("disease_type", "")).strip():
                errors.append(f"第{idx + 2}行: 病害类型为空，已跳过")
                continue
            docs.append(build_case_markdown(r))
            # 病害归一：录入端受控词表（泥浆翻冒→唧泥…），未知原文保留
            disease_code, disease_std = disease_map.normalize_disease(str(r.get("disease_type", "")))
            payloads.append({
                "ref": f"tenant{tenant_id}-{uuid.uuid4().hex[:8]}",
                "tenant_id": tenant_id,
                "project": str(r.get("project", "")),
                "disease_type": disease_std or str(r.get("disease_type", "")),  # 标准名（未知则原文）
                "disease_raw": str(r.get("disease_type", "")),                   # 原始写法，可查
                "disease_code": disease_code,                                    # 标准码（结构化过滤用）
                "disease_level": str(r.get("disease_level", "")),
                "road_type": str(r.get("road_type", "")),
                "treatment": str(r.get("treatment", "")),                        # 处置方式（独立字段）
                "unit_price": str(r.get("unit_price", "")),
                "area": str(r.get("area", "")),
                "year": str(r.get("year", "")),
                "source_file": filename,
                "excel_row": idx + 2,
            })
        except Exception as e:
            errors.append(f"第{idx + 2}行: {e}")

    if not docs:
        return {"success_rows": 0, "failed_rows": len(errors), "errors": errors, "total": len(df)}

    client = retrieval.get_client()
    collection = f"collection_tenant_{tenant_id}"
    retrieval.ensure_collection(client, collection)
    n = retrieval.upsert_documents(client, collection, docs, payloads)

    return {
        "success_rows": n,
        "failed_rows": len(errors),
        "errors": errors[:20],
        "total": len(df),
        "collection": collection,
        "filename": filename,
    }
