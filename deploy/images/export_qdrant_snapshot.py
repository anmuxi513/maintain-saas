# -*- coding: utf-8 -*-
"""从本地 Qdrant 导出集合快照（供上传到目标服务器恢复）

用途：把"在服务器上跑 seed（CPU 推理，1~3 小时）"换成"本地建好 → 导出快照 → 服务器恢复（分钟级）"。

用法：
    python deploy/images/export_qdrant_snapshot.py                     # 默认导出 5 个知识库集合
    python deploy/images/export_qdrant_snapshot.py --collections a b   # 指定集合
    python deploy/images/export_qdrant_snapshot.py --url http://127.0.0.1:6333

默认源：本机生产容器内的 Qdrant（127.0.0.1:6333，集合已完整入库）
输出：  local/qdrant_snapshots/<collection>.snapshot
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "deploy").is_dir() and (p / "services").is_dir())
OUT = ROOT / "local" / "qdrant_snapshots"

DEFAULT_COLLECTIONS = [
    "collection_general_maintain",
    "collection_jtg5310_full",
    "collection_asphalt_spec_full",
    "collection_cement_pavement_full",
    "collection_cjj36_full",
]


def post(url: str, timeout: int = 600):
    req = urllib.request.Request(url, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def get_json(url: str, timeout: int = 60):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def download(url: str, dest: Path, timeout: int = 900):
    with urllib.request.urlopen(url, timeout=timeout) as r, dest.open("wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:6333", help="源 Qdrant 地址")
    ap.add_argument("--collections", nargs="*", default=DEFAULT_COLLECTIONS)
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    print(f"源 Qdrant: {args.url}\n输出目录 : {OUT.relative_to(ROOT)}\n")

    ok = 0
    for name in args.collections:
        try:
            info = get_json(f"{args.url}/collections/{name}")
            points = info["result"]["points_count"]
        except Exception as exc:                       # noqa: BLE001
            print(f"  [SKIP] {name}: 读取失败 {type(exc).__name__}: {exc}")
            continue
        if points <= 0:
            print(f"  [SKIP] {name}: 空集合（0 点）")
            continue
        try:
            snap = post(f"{args.url}/collections/{name}/snapshots?wait=true")
            snap_name = snap["result"]["name"]
            dest = OUT / f"{name}.snapshot"
            download(f"{args.url}/collections/{name}/snapshots/{snap_name}", dest)
            mb = dest.stat().st_size / 1024 / 1024
            print(f"  [OK]   {name}: {points} 点 → {dest.name} ({mb:.1f} MB)")
            ok += 1
        except Exception as exc:                       # noqa: BLE001
            print(f"  [FAIL] {name}: {type(exc).__name__}: {exc}")

    print(f"\n完成：成功 {ok}/{len(args.collections)} 个集合快照")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
