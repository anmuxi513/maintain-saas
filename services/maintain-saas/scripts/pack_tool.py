# -*- coding: utf-8 -*-
"""补充包工具（pack_tool）：列表 / 校验 / 安装 / 卸载 / 绑定 / 差异 / 内核纯净度

用途：把"加一个地区"变成**纯数据操作**——加目录、校验、绑定，全程不改内核代码。

用法（在 services/maintain-saas 下执行）：
    python scripts/pack_tool.py list
    python scripts/pack_tool.py validate demo-x
    python scripts/pack_tool.py install tests/packs/demo-x --to local
    python scripts/pack_tool.py uninstall demo-x
    python scripts/pack_tool.py bind hneg demo-x --priority 150
    python scripts/pack_tool.py unbind hneg demo-x
    python scripts/pack_tool.py diff _kernel demo-x
    python scripts/pack_tool.py purity
退出码 0 = 成功。
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app.services import cause_pack as cp          # noqa: E402

REQUIRED_MANIFEST = ("id", "name", "kind", "version")


def _find(name: str, reg: cp.Registry) -> cp.Pack:
    if name in reg.packs:
        return reg.packs[name]
    p = Path(name)
    if p.is_dir():
        mf = next((p / f for f in ("pack.json", "pack.yaml", "pack.yml") if (p / f).is_file()), None)
        if mf:
            return cp.Pack(p, cp._load_doc(mf))
    sys.exit(f"[ERR] 找不到包：{name}")


def cmd_list(reg: cp.Registry, _a):
    print(f"内核版本 {cp.CORE_VERSION}｜schema {cp.SCHEMA_VERSION}")
    print(f"搜索目录：{', '.join(str(d) for d in reg.dirs)}")
    for p in sorted(reg.packs.values(), key=lambda x: (x.kind == "kernel", -x.priority, x.id)):
        print(f"  {p.label():28} kind={p.kind:8} priority={p.priority:<4} "
              f"数据前提={','.join(p.requires_data) or '-'}")
        print(f"      来源：{reg.sources.get(p.id, '')}")
    if reg.errors:
        print("解析错误：")
        for e in reg.errors:
            print("  " + e)
    return 1 if reg.errors else 0


def cmd_validate(reg: cp.Registry, a):
    pack = _find(a.pack, reg)
    errs, warns = [], []
    for k in REQUIRED_MANIFEST:
        if not pack.m.get(k):
            errs.append(f"manifest 缺少 {k}")
    if reg.errors:
        errs += reg.errors
    if not cp.kernel_compatible(pack.kernel_compat):
        errs.append(f"kernel_compat 『{pack.kernel_compat}』与内核 {cp.CORE_VERSION} 不兼容")
    for key, rel in (pack.files or {}).items():
        if not (pack.root / rel).is_file():
            errs.append(f"files.{key} 指向的文件不存在：{rel}")
    if pack.kind == "region" and not (pack.applies_when or pack.forbidden_when):
        warns.append("地区包既没有 applies_when 也没有 forbidden_when → 只能靠显式绑定生效，建议补上适用条件")
    if pack.kind == "region" and not pack.requires_data:
        warns.append("未声明 requires_data → 无法判断数据前提是否满足")
    hol = pack.holidays() or {}
    years = hol.get("years") or []
    if years:
        missing = [y for y in years if not (hol.get("calendars") or {}).get(str(y))]
        if missing:
            errs.append(f"日历年份缺数据：{missing}")
        warns.append(f"日历覆盖年份：{sorted(years)}（中国日历每年 11~12 月更新，注意过期）")
    prof = pack.profile() or {}
    bad = [k for k, v in prof.items()
           if not k.startswith("_") and k not in ("note", "说明")
           and not isinstance(v, (int, float, dict))]
    if bad:
        warns.append(f"profile 字段值类型异常（建议 number 或 {{value, source}}）：{bad}")
    print(f"包 {pack.label()}（{pack.root}）")
    for e in errs:
        print("  [ERR]  " + e)
    for w in warns:
        print("  [WARN] " + w)
    if not errs and not warns:
        print("  [OK]   校验通过")
    print(f"→ {'不通过' if errs else '通过'}（错误 {len(errs)}，提示 {len(warns)}）")
    return 1 if errs else 0


def cmd_install(_reg, a):
    src = Path(a.pack_dir)
    if not src.is_dir():
        sys.exit(f"[ERR] 源目录不存在：{src}")
    dest_root = Path(a.to) if a.to and Path(a.to).is_absolute() else (
        cp.pack_search_dirs()[1] if a.to == "local" else Path(a.to or cp.pack_search_dirs()[1]))
    dest = dest_root / src.name
    dest_root.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    print(f"[OK] 已安装 {src.name} → {dest}")
    print("     提示：后端进程内的包缓存需重启服务或调用 /api/v1/cause/packs 后重新加载")
    return 0


def cmd_uninstall(reg: cp.Registry, a):
    pack = None
    for d in reg.dirs[1:]:                      # 只允许卸载私有目录里的包（内置包受保护）
        cand = d / a.pack_id
        if cand.is_dir():
            pack = cand
            break
    if pack is None:
        sys.exit(f"[ERR] 私有包目录里没有 {a.pack_id}（内置包不可卸载）")
    shutil.rmtree(pack)
    print(f"[OK] 已卸载 {pack}")
    return 0


def cmd_bind(_reg, a):
    from app.services import cause_store as cs
    cs.ensure_schema()
    if a.action == "unbind":
        n = cs.unbind_pack(a.tenant, a.pack_id)
        print(f"[OK] 已解绑 {a.pack_id} → {a.tenant}（删除 {n} 行）")
    else:
        cs.bind_pack(a.tenant, a.pack_id, priority=a.priority, note=a.note or "pack_tool")
        print(f"[OK] 已绑定 {a.pack_id} → {a.tenant}（priority={a.priority}）")
    print("     当前绑定：" + ", ".join(
        f"{b['pack_id']}(p{b['priority']})" for b in cs.list_bindings(a.tenant)) or "（无）")
    return 0


def cmd_diff(reg: cp.Registry, a):
    pa, pb = _find(a.pack_a, reg), _find(a.pack_b, reg)
    print(f"对比 {pa.label()} → {pb.label()}")
    ka = (((pa.doc("variable_rules") or {}).get("matrix") or {}).get("cells") or {}) or pa.doc("matrix") or {}
    kb = pb.doc("matrix") or {}
    ka_cells = ka.get("cells") or ka
    kb_cells = kb.get("cells") or kb
    morphs = sorted(set(ka_cells) | set(kb_cells))
    changed = 0
    for m in morphs:
        cells = sorted(set((ka_cells.get(m) or {})) | set((kb_cells.get(m) or {})))
        for c in cells:
            va, vb = (ka_cells.get(m) or {}).get(c), (kb_cells.get(m) or {}).get(c)
            if va != vb:
                changed += 1
                print(f"  {m}.{c}: {va} → {vb}")
    print(f"矩阵差异 {changed} 格")
    va = {(v.get("method"), v.get("target")) for v in pa.verification()}
    vb = {(v.get("method"), v.get("target")) for v in pb.verification()}
    if vb - va:
        print("新增验证手段：")
        for m, t in sorted(vb - va):
            print(f"  + {m} → {t}")
    print(f"profile 键：{sorted(set(pa.profile()) | set(pb.profile()))}")
    return 0


def cmd_purity(reg: cp.Registry, _a):
    v = cp.purity_violations(reg)
    if v:
        print("[FAIL] 内核出现地区专名（应改为放包里）：")
        for x in v:
            print("  " + x)
        return 1
    print("[OK] 内核纯净度检查通过：地区专名 0 命中")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("validate"); p.add_argument("pack")
    p = sub.add_parser("install"); p.add_argument("pack_dir"); p.add_argument("--to", default="local")
    p = sub.add_parser("uninstall"); p.add_argument("pack_id")
    p = sub.add_parser("bind"); p.add_argument("tenant"); p.add_argument("pack_id")
    p.add_argument("--priority", type=int, default=100); p.add_argument("--note", default="")
    p = sub.add_parser("unbind"); p.add_argument("tenant"); p.add_argument("pack_id")
    p = sub.add_parser("diff"); p.add_argument("pack_a"); p.add_argument("pack_b")
    sub.add_parser("purity")
    a = ap.parse_args()
    a.action = "unbind" if a.cmd == "unbind" else "bind"
    reg = cp.Registry()
    fn = {"list": cmd_list, "validate": cmd_validate, "install": cmd_install, "uninstall": cmd_uninstall,
          "bind": cmd_bind, "unbind": cmd_bind, "diff": cmd_diff, "purity": cmd_purity}[a.cmd]
    sys.exit(fn(reg, a) or 0)


if __name__ == "__main__":
    main()
