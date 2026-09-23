# -*- coding: utf-8 -*-
"""补充包运行时（K1）：扫描 → 解析 → 匹配 → 合并（格子级覆盖）→ 冲突留痕。

设计要点（对应需求 §3）：
  - **内核（K0）不含任何地区专有内容**；地区知识以"补充包"（K2）形式挂载，
    新增地区 = 加一个包目录 + 绑到租户，**不需要改任何内核代码**；
  - 包格式：**JSON 为准**（标准库解析，生产离线镜像无需 PyYAML）；
    若环境里有 PyYAML，也接受 .yaml/.yml（便于手工维护私有包）；
  - 合并语义：**字段级**（本地校准值 > 包默认 > 内核默认）+ **矩阵格子级 patch**；
    冲突按 priority（市州级 200 > 省级 100 > 国家级 50）+ 更具体者胜，**全部写入 resolution 留痕**；
  - 护栏：kernel_compat 不匹配 / forbidden_when 命中 → 拒绝加载并记录原因（不得跨区套用）。

包目录契约见 `packs/README.md`；内核包在 `packs/_kernel/`。
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, timedelta
from pathlib import Path

KERNEL_ID = "_kernel"
CORE_VERSION = "3.0"          # 内核语义版本（engine_version 里会带）
SCHEMA_VERSION = "v3"         # 输出 schema 版本

MANIFEST_FILES = ("pack.json", "pack.yaml", "pack.yml")
PACK_FALLBACK_FILES = ("pack.json", "pack.yaml", "pack.yml")


# ---------------------------------------------------------------- 基础解析

def _load_doc(path: Path):
    """读包文件：.json 用标准库；.yaml/.yml 需 PyYAML（可选，生产未内置）。"""
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return json.loads(text)
    try:
        import yaml  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"{path.name} 是 YAML 包，但当前环境没有 PyYAML（生产离线镜像未内置）→ 请改用 JSON 包"
        ) from exc
    return yaml.safe_load(text)


def service_root() -> Path:
    """服务根目录（…/services/maintain-saas）"""
    return Path(__file__).resolve().parents[2]


def pack_search_dirs() -> list[Path]:
    """包搜索路径（先内置、后私有 → 同名包以私有为准）
    1) 服务内置：<service>/packs
    2) 本机私有：<workspace>/local/packs（不入库，客户保密判据放这里）
    3) 环境变量 CAUSE_PACK_DIRS（逗号分隔，优先级最高；服务器上可用 /opt/maintain/packs）
    """
    root = service_root()
    dirs = [root / "packs", root.parent.parent / "local" / "packs"]
    env = os.environ.get("CAUSE_PACK_DIRS", "").strip()
    if env:
        dirs += [Path(p.strip()) for p in env.split(",") if p.strip()]
    return dirs


def _ver_tuple(v: str) -> tuple:
    nums = re.findall(r"\d+", str(v or "0"))
    return tuple(int(x) for x in (nums + ["0", "0", "0"])[:3])


def kernel_compatible(expr: str, core: str = CORE_VERSION) -> bool:
    """支持 ">=3.0 <4" / ">=3.0" / ">=3.0 <=3.9" 这类简单区间"""
    if not expr:
        return True
    c = _ver_tuple(core)
    for part in str(expr).split():
        m = re.match(r"^(>=|<=|>|<|==)?\s*(\d+(?:\.\d+)*)$", part.strip())
        if not m:
            continue
        op, ver = m.group(1) or "==", _ver_tuple(m.group(2))
        if op == ">=" and not c >= ver:
            return False
        if op == "<=" and not c <= ver:
            return False
        if op == ">" and not c > ver:
            return False
        if op == "<" and not c < ver:
            return False
        if op == "==" and not c == ver:
            return False
    return True


# ---------------------------------------------------------------- 包对象

class Pack:
    """一个补充包（内核包也是包，只是 kind=kernel 且 priority 最低）"""

    def __init__(self, root: Path, manifest: dict):
        self.root = root
        self.m = manifest or {}
        self.id = str(self.m.get("id") or root.name)
        self.name = str(self.m.get("name") or self.id)
        self.kind = str(self.m.get("kind") or "region")
        self.version = str(self.m.get("version") or "0.0.0")
        self.priority = int(self.m.get("priority") or 0)
        self.applies_when = self.m.get("applies_when") or {}
        self.forbidden_when = self.m.get("forbidden_when") or {}
        self.parents = list(self.m.get("parents") or [])
        self.requires_data = list(self.m.get("requires_data") or [])
        self.kernel_compat = str(self.m.get("kernel_compat") or "")
        self.files = self.m.get("files") or {}
        self._cache: dict = {}

    # -- 读取包内文档（缺文件返回 {} / ""）
    def doc(self, key: str, default=None):
        if key in self._cache:
            return self._cache[key]
        rel = self.files.get(key)
        candidates = [rel] if rel else []
        for ext in (".json", ".yaml", ".yml", ".md"):
            candidates.append(f"{key}{ext}")
        val = default if default is not None else {}
        for cand in candidates:
            if not cand:
                continue
            p = self.root / cand
            if p.is_file():
                val = _load_doc(p) if p.suffix != ".md" else p.read_text(encoding="utf-8")
                break
        self._cache[key] = val
        return val

    def profile(self) -> dict:
        return self.doc("profile") or {}

    def matrix_patch(self) -> dict:
        d = self.doc("matrix") or {}
        return d.get("cells") or d.get("patch") or {}

    def overlays(self) -> list:
        d = self.doc("overlays") or {}
        return d.get("overlays") or d.get("features") or []

    def verification(self) -> list:
        d = self.doc("verification") or {}
        return d.get("items") or d.get("suggestions") or []

    def couplings(self) -> dict:
        return (self.doc("couplings") or {}).get("types") or {}

    def narrative(self) -> str:
        n = self.doc("narrative")
        return n if isinstance(n, str) else ""

    def holidays(self) -> dict:
        return self.doc("holidays") or {}

    def geology(self) -> dict:
        return self.doc("geology") or {}

    def label(self) -> str:
        return f"{self.id}@{self.version}"

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Pack {self.label()} kind={self.kind} priority={self.priority}>"


class Registry:
    """包仓库：扫描磁盘 → {pack_id: Pack}"""

    def __init__(self, dirs: list[Path] | None = None):
        self.dirs = [Path(d) for d in (dirs if dirs is not None else pack_search_dirs())]
        self.packs: dict[str, Pack] = {}
        self.sources: dict[str, str] = {}
        self.errors: list[str] = []
        self.reload()

    def reload(self) -> None:
        self.packs, self.sources, self.errors = {}, {}, []
        for d in self.dirs:
            if not d.is_dir():
                continue
            for child in sorted(d.iterdir()):
                if not child.is_dir():
                    continue
                mf = next((child / f for f in MANIFEST_FILES if (child / f).is_file()), None)
                if mf is None:
                    continue
                try:
                    pack = Pack(child, _load_doc(mf))
                except Exception as exc:  # noqa: BLE001
                    self.errors.append(f"{child}: 解析失败 {type(exc).__name__}: {exc}")
                    continue
                if not pack.id:
                    self.errors.append(f"{child}: manifest 缺少 id")
                    continue
                self.packs[pack.id] = pack      # 后扫描的（优先级更高）覆盖先扫描的
                self.sources[pack.id] = str(mf)

    @property
    def kernel(self) -> Pack:
        p = self.packs.get(KERNEL_ID)
        if p is None:
            raise RuntimeError(f"内核包缺失：{KERNEL_ID}（检查 packs/_kernel/pack.json）")
        return p

    def region_packs(self) -> list[Pack]:
        return [p for p in self.packs.values() if p.kind != "kernel"]

    def labels(self, ids: list[str] | None = None) -> list[str]:
        src = self.packs if ids is None else {i: self.packs[i] for i in ids if i in self.packs}
        return [f"{p.label()}" for p in sorted(src.values(), key=lambda x: (x.kind == "kernel", x.id))]


# ---------------------------------------------------------------- 条件匹配

def _cmp(value, cond) -> bool:
    """单字段条件：{min,max,in,not_in,eq}"""
    if value is None:
        return False
    if isinstance(cond, dict):
        if "in" in cond and value not in cond["in"]:
            return False
        if "not_in" in cond and value in cond["not_in"]:
            return False
        if "eq" in cond and value != cond["eq"]:
            return False
        try:
            if "min" in cond and float(value) < float(cond["min"]):
                return False
            if "max" in cond and float(value) > float(cond["max"]):
                return False
        except (TypeError, ValueError):
            return False
        return True
    return value == cond


def cond_match(cond: dict, facts: dict) -> tuple[bool, list[str]]:
    """条件匹配（facts：climate_type / overlays / country / province / soil_type …）
    返回 (是否全部命中, 命中的字段名列表)。支持 "or" 子条件（任一命中即算）。"""
    if not cond:
        return True, []
    hits: list[str] = []
    for key, sub in cond.items():
        if key == "or":
            sub_hit = False
            for k2, c2 in (sub or {}).items():
                if _cmp(facts.get(k2), c2):
                    sub_hit = True
                    hits.append(k2)
            if not sub_hit:
                return False, hits
            continue
        val = facts.get(key)
        if key in ("climate_type", "overlays") and isinstance(sub, list):
            if isinstance(val, list):
                if not set(sub) & set(val):
                    return False, hits
                hits.append(key)
                continue
            if val in sub:
                hits.append(key)
                continue
            return False, hits
        if not _cmp(val, sub):
            return False, hits
        hits.append(key)
    return True, hits


# ---------------------------------------------------------------- 选择与合并

def select(registry: Registry, facts: dict, bound_ids: list[str] | None = None) -> tuple[list[Pack], list[dict]]:
    """选出本次生效的包（内核恒定生效）。

    规则：① 只考虑已绑定（bound_ids 为空时=全部地区包，便于演示/未绑定租户）；
          ② **显式绑定的包不再要求 applies_when 命中**（绑定即意图；适用于"数据还没接入、
             先按包校准值判定"的场景），未绑定的包才按 applies_when 自动匹配；
          ③ forbidden_when 命中 → 拒绝（跨区套用护栏，绑定也不例外）；
          ④ kernel_compat 不匹配 → 拒绝；⑤ 依赖包（parents）自动补齐。
    """
    chosen: dict[str, Pack] = {KERNEL_ID: registry.kernel}
    rejected: list[dict] = []
    bound = set(bound_ids) if bound_ids else None

    for pack in registry.region_packs():
        if bound is not None and pack.id not in bound:
            continue
        explicit = pack.id in bound if bound else False
        if pack.forbidden_when:
            hit, keys = cond_match(pack.forbidden_when, facts)
            if hit and facts:
                rejected.append({"pack": pack.label(), "reason": f"forbidden_when 命中（{keys}）→ 跨区套用护栏拒绝"})
                continue
        if pack.applies_when and not explicit:
            hit, keys = cond_match(pack.applies_when, facts)
            if not hit:
                continue
        if not kernel_compatible(pack.kernel_compat):
            rejected.append({"pack": pack.label(),
                             "reason": f"kernel_compat 『{pack.kernel_compat}』与内核 {CORE_VERSION} 不兼容"})
            continue
        chosen[pack.id] = pack

    # 依赖合并
    changed = True
    while changed:
        changed = False
        for p in list(chosen.values()):
            for pid in p.parents:
                if pid not in chosen:
                    if pid in registry.packs:
                        chosen[pid] = registry.packs[pid]
                        changed = True
                    else:
                        rejected.append({"pack": p.label(), "reason": f"依赖包缺失：{pid}"})

    # 排序：内核**最先**（合并时被地区包覆盖：实测 > 包校准值 > 内核默认），
    # 其后按 priority 升序（高 priority 后合并 → 生效）
    ordered = sorted(chosen.values(), key=lambda p: (p.kind != "kernel", p.priority, p.id))
    return ordered, rejected


def merge(packs: list[Pack]) -> dict:
    """把多个包合并成一份"生效判据"（字段级 + 矩阵格子级 patch），并留痕。"""
    merged = {
        "profile": {}, "matrix_patch": {}, "overlays": [], "verification": [],
        "couplings": {}, "holidays": {}, "geology": {}, "narratives": [],
        "requires_data": [], "resolution": [],
    }
    seen_overlay: dict[str, str] = {}
    seen_verify: set[str] = set()

    for p in packs:                       # 已按 priority 升序 → 后者覆盖前者
        for k, v in (p.profile() or {}).items():
            if isinstance(v, dict) and "value" in v:
                merged["profile"][k] = v.get("value")
                merged["resolution"].append({"field": f"profile.{k}", "value": v.get("value"),
                                             "source": p.label(), "note": v.get("source", "pack 校准值")})
            else:
                prev = merged["profile"].get(k)
                merged["profile"][k] = v
                if prev is not None and prev != v:
                    merged["resolution"].append({"field": f"profile.{k}", "value": v, "source": p.label(),
                                                 "note": f"覆盖前值 {prev}（priority={p.priority} 更高）"})
        for morph, cells in (p.matrix_patch() or {}).items():
            tgt = merged["matrix_patch"].setdefault(morph, {})
            for axis, strength in (cells or {}).items():
                if tgt.get(axis) != strength:
                    merged["matrix_patch"][morph][axis] = strength
                    merged["resolution"].append({"field": f"matrix.{morph}.{axis}", "value": strength,
                                                 "source": p.label(), "note": "格子级覆盖"})
        for ov in (p.overlays() or []):
            oid = str(ov.get("id") or ov.get("name"))
            if oid in seen_overlay:
                continue
            seen_overlay[oid] = p.label()
            merged["overlays"].append({**ov, "_pack": p.label()})
        for v in (p.verification() or []):
            key = f"{v.get('method')}|{v.get('target')}"
            if key in seen_verify:
                continue
            seen_verify.add(key)
            merged["verification"].append({**v, "_pack": p.label()})
        merged["couplings"].update(p.couplings() or {})
        merged["holidays"].update(p.holidays() or {})
        merged["geology"].update(p.geology() or {})
        cities = p.doc("cities") or {}
        if cities.get("cities") and not merged.get("cities"):
            merged["cities"] = cities
        if p.narrative():
            merged["narratives"].append((p.label(), p.narrative()))
        for d in p.requires_data:
            if d not in merged["requires_data"]:
                merged["requires_data"].append(d)

    # 按优先级/证据强度排序验证建议
    order = {"高": 0, "中": 1, "低": 2}
    merged["verification"].sort(key=lambda x: order.get(str(x.get("priority")), 3))
    return merged


def pack_block(packs: list[Pack], merged: dict, region: dict, matrix: dict) -> str:
    """给 LLM 的"区域知识包"提示块（判据 + 矩阵 + 专属验证手段）"""
    lines = ["【区域知识包（本次生效）】"]
    lines.append("生效包：" + "、".join(p.label() for p in packs))
    if merged["resolution"]:
        lines.append("合并留痕（校准值/冲突解决）：")
        for r in merged["resolution"][:12]:
            lines.append(f"  - {r['field']} = {r['value']}（来自 {r['source']}：{r['note']}）")
    if merged["overlays"]:
        lines.append("本区叠加特征：")
        for ov in merged["overlays"][:16]:
            lines.append(f"  - {ov.get('name')}（{ov.get('impact', '')}）[{ov.get('_pack', '')}]")
    if merged["geology"]:
        g = merged["geology"]
        lines.append("本区地质/特殊土判据：")
        for k, v in list(g.items())[:12]:
            if isinstance(v, dict):
                lines.append(f"  - {v.get('name', k)}：{v.get('points') or v.get('mechanism') or ''}")
            else:
                lines.append(f"  - {k}：{v}")
    lines.append("本区归因矩阵（决定性变量口径，* 表示决定性）：")
    for morph in list(matrix.get("cells", {}).keys())[:16]:
        cells = matrix["cells"][morph]
        strong = [f"{a}*" if s in ("决定", "强") else a for a, s in cells.items()]
        lines.append(f"  - {morph}：{' + '.join(strong) if strong else '各变量均弱'}")
    if merged["verification"]:
        lines.append("本区专用验证手段（优先用这些）：")
        for v in merged["verification"][:10]:
            lines.append(f"  - [{v.get('priority', '中')}] {v.get('method')} → {v.get('target', '')}")
    notes = holiday_notes(merged)
    if notes:
        lines.append("本区节假日与荷载节律（判据，须按此判定方向，不得预设『加剧』）：")
        for n in notes[:10]:
            lines.append(f"  - {n}")
    cities = (merged.get("cities") or {}).get("cities") or []
    if cities:
        lines.append("本区市州速查（第 1~3 优先排查方向；市域内部差异仍显著，须下沉路段级核对地质与采矿资料）：")
        for c in cities[:12]:
            lines.append(f"  - {c.get('name')}：{'／'.join(c.get('top3') or [])}")
        for n in ((merged.get("cities") or {}).get("cross_notes") or [])[:3]:
            lines.append(f"  · {n}")
    if region:
        lines.append(f"区域判定（程序给出，不得改写）：{region.get('climate_type')}"
                     f"｜叠加：{'、'.join(region.get('overlays') or []) or '无'}"
                     f"｜主控：{'、'.join(region.get('main_controls') or []) or '未知'}"
                     f"｜范式：{region.get('analysis_paradigm')}"
                     f"｜判定置信度：{region.get('determination_confidence')}")
        if region.get("calibration_note"):
            lines.append(f"阈值体系：{region.get('threshold_system')}；校准说明：{region.get('calibration_note')}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 内核纯净度

def purity_violations(registry: Registry | None = None) -> list[str]:
    """内核纯净度检查：内核文件里不得出现地区专名（保证"加包不改内核"可验证）"""
    reg = registry or Registry()
    purity = (reg.kernel.m.get("purity") or {})
    words = purity.get("forbidden_words") or []
    root = service_root()
    out: list[str] = []
    for rel in purity.get("targets") or []:
        path = root / rel
        if not path.is_file():
            continue
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for w in words:
                if w in line:
                    out.append(f"{rel}:{i}: 命中地区专名『{w}』→ {line.strip()[:80]}")
    return out


def registry_summary(registry: Registry | None = None) -> dict:
    reg = registry or Registry()
    return {
        "core_version": CORE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "search_dirs": [str(d) for d in reg.dirs],
        "packs": [{"id": p.id, "name": p.name, "kind": p.kind, "version": p.version,
                   "priority": p.priority, "requires_data": p.requires_data,
                   "source": reg.sources.get(p.id, "")} for p in
                  sorted(reg.packs.values(), key=lambda x: (x.kind == "kernel", -x.priority, x.id))],
        "errors": reg.errors,
        "purity_violations": purity_violations(reg),
    }


# ---------------------------------------------------------------- 包日历装配（让"包接了真的生效"）

_DEFAULT_REGISTRY: Registry | None = None


def default_registry(reload: bool = False) -> Registry:
    """进程内缓存的包仓库（批量分析时避免每段重扫目录）"""
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None or reload:
        _DEFAULT_REGISTRY = Registry()
    return _DEFAULT_REGISTRY


def holiday_overlay(merged: dict) -> dict:
    """把包里的日历摊平成 {ISO 日期: {is_holiday, holiday_name, is_free_toll, ...}}

    包的日历是**真日历年**（含免费通行/禁行/调休补班），优先于库里的 mock 日历；
    调休补班日不是假期但是通勤高峰，单独标记（归因时不可漏）。
    """
    hol = (merged or {}).get("holidays") or {}
    out: dict = {}
    for _year, items in (hol.get("calendars") or {}).items():
        for it in (items or []):
            start = it.get("start")
            if not start:
                continue
            try:
                d0 = date.fromisoformat(str(start)[:10])
                d1 = date.fromisoformat(str(it.get("end") or start)[:10])
            except ValueError:
                continue
            cur = d0
            while cur <= d1:
                out[cur.isoformat()] = {
                    "is_holiday": True,
                    "holiday_name": it.get("name") or "",
                    "holiday_days": int(it.get("days") or ((d1 - d0).days + 1)),
                    "is_free_toll": bool(it.get("free_toll")),
                    "traffic_level": it.get("load") or "高",
                    "source": "pack",
                }
                cur += timedelta(days=1)
    for s in hol.get("makeup_workdays") or []:
        d = out.setdefault(str(s)[:10], {})
        d.update({"is_holiday": False, "holiday_name": "调休补班日", "traffic_level": "高",
                  "is_free_toll": False, "source": "pack"})
    return out


def holiday_notes(merged: dict) -> list:
    """包里的节假日与荷载节律说明（给 LLM 的判据块用）"""
    hol = (merged or {}).get("holidays") or {}
    out = []
    for k in ("weekend_rule", "truck_ban", "load_rhythm", "windows"):
        v = hol.get(k)
        if isinstance(v, str) and v:
            out.append(v)
        elif isinstance(v, dict):
            out += [f"{kk}：{vv}" for kk, vv in v.items()]
        elif isinstance(v, list):
            out += [str(x) for x in v]
    out += [str(x) for x in (hol.get("notes") or [])]
    return out
