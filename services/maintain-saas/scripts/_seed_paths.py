# -*- coding: utf-8 -*-
"""种子文件路径解析（同时兼容生产布局与仓库布局）

生产布局（部署到服务器/NAS）：
    /opt/maintain/maintain-saas/scripts/  →  种子在 /opt/maintain/data/
仓库布局（本机工作区）：
    <工作区>/services/maintain-saas/scripts/  →  种子在 <工作区>/data/

解析顺序：
    1) 环境变量 SEED_DATA_DIR（显式指定，优先级最高）
    2) 上溯目录中第一个**确实含目标文件**的 data/
    3) 退化为第一个存在的 data/ 目录（便于报错信息里给出真实尝试路径）

用法：
    from _seed_paths import seed_file
    SRC = seed_file("JTG_T_5310-2026.txt")
"""
import os
from pathlib import Path


def data_dir(filename: str) -> Path:
    here = Path(__file__).resolve()          # .../scripts/_seed_paths.py
    cands: list[Path] = []

    env = os.environ.get("SEED_DATA_DIR", "").strip()
    if env:
        cands.append(Path(env))

    # parents[0]=scripts, [1]=maintain-saas, [2]=维护目录(生产=/opt/maintain, 仓库=services), [3]=再上一级
    for up in (2, 3):
        try:
            cands.append(here.parents[up] / "data")
        except IndexError:
            pass

    for c in cands:                          # 命中真实文件优先
        if (c / filename).is_file():
            return c
    for c in cands:                          # 否则取第一个存在的目录
        if c.is_dir():
            return c
    return cands[0] if cands else Path("data")


def seed_file(filename: str) -> Path:
    """返回种子文件完整路径（不保证存在，调用方负责校验并给出可读报错）"""
    return data_dir(filename) / filename


def describe_attempts(filename: str) -> str:
    """找不到种子文件时，给出已尝试过的路径，便于排障"""
    here = Path(__file__).resolve()
    tried = [str(Path(os.environ["SEED_DATA_DIR"]) / filename)] if os.environ.get("SEED_DATA_DIR") else []
    for up in (2, 3):
        try:
            tried.append(str(here.parents[up] / "data" / filename))
        except IndexError:
            pass
    return " | ".join(tried)
