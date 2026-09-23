# -*- coding: utf-8 -*-
"""补充包运行时（K1 `cause_pack.py`）单测 —— pytest 版，不依赖 DB / LLM / 网络。

覆盖：内核加载与纯净度、条件匹配（min/max/in/列表 any-of/or）、kernel_compat 区间、
显式绑定 vs applies_when、forbidden_when 护栏、parents 依赖带出、字段级合并 +
矩阵格子级 patch + resolution 留痕、holiday_overlay 摊平与调休补班、holiday_notes。

运行：
    cd services/maintain-saas
    python -m pytest tests/test_cause_packs.py -q
"""
import json
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.services import cause_pack as cp  # noqa: E402

PACKS_DIR = BASE / "packs"
TESTS_PACKS_DIR = BASE / "tests" / "packs"


# ---------------------------------------------------------------- 夹具/工具

def make_pack(tmp_path: Path, pack_id: str, *, priority: int = 100, profile: dict | None = None,
              matrix: dict | None = None, manifest_extra: dict | None = None) -> cp.Pack:
    """在临时目录造一个最小可加载的包（不触碰仓库里的 packs/）。"""
    d = tmp_path / pack_id
    d.mkdir(parents=True, exist_ok=True)
    manifest = {"id": pack_id, "name": pack_id, "kind": "region", "version": "1.0.0",
                "priority": priority, "kernel_compat": ">=3.0 <4", "files": {}}
    manifest.update(manifest_extra or {})
    if profile is not None:
        (d / "profile.json").write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
        manifest["files"]["profile"] = "profile.json"
    if matrix is not None:
        (d / "matrix.json").write_text(json.dumps({"cells": matrix}, ensure_ascii=False), encoding="utf-8")
        manifest["files"]["matrix"] = "matrix.json"
    (d / "pack.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return cp.Pack(d, manifest)


def registry_with(tmp_path: Path) -> cp.Registry:
    """真内核 + 临时包目录（后者优先级更高，只用于本次测试）。"""
    return cp.Registry([PACKS_DIR, tmp_path])


def ids(packs) -> list:
    return [p.id for p in packs]


@pytest.fixture()
def demo_registry() -> cp.Registry:
    return cp.Registry([PACKS_DIR, TESTS_PACKS_DIR])


# ---------------------------------------------------------------- 内核加载

def test_内核加载成功且无解析错误():
    reg = cp.Registry([PACKS_DIR])       # 只扫仓库内置包，不受本机私有 local/packs 影响
    assert reg.errors == []
    assert cp.KERNEL_ID in reg.packs
    k = reg.kernel
    assert k.kind == "kernel"
    assert k.priority == 0                     # 内核优先级最低，任何包都能覆盖它
    assert k.version == "3.0.0"
    assert k.label() == "_kernel@3.0.0"
    assert cp.kernel_compatible(k.kernel_compat) is True
    # 内核必备文档都能读到
    for key in ("regions", "variable_rules", "confidence", "visualization"):
        assert k.doc(key), f"内核缺少 {key}"
    assert k.doc("regions")["paradigms"]["arid_event"]["rainfall_method"] == "event"


def test_内核纯净度零违例():
    reg = cp.Registry([PACKS_DIR])
    assert cp.purity_violations(reg) == []
    summary = cp.registry_summary(reg)
    assert summary["purity_violations"] == []
    assert summary["core_version"] == cp.CORE_VERSION
    assert summary["schema_version"] == cp.SCHEMA_VERSION
    assert summary["errors"] == []
    assert cp.KERNEL_ID in [p["id"] for p in summary["packs"]]


def test_内核纯净度能够抓到地区专名(monkeypatch, tmp_path):
    """把 service_root 指到临时目录，验证检查器本身有效（不改仓库文件）。"""
    bad = tmp_path / "cause_bad.py"
    bad.write_text("# 本行含地区专名：湖南某路段\n", encoding="utf-8")
    reg = cp.Registry([PACKS_DIR])            # 先按真实 service_root 加载（否则找不到内核）
    reg.kernel.m["purity"] = dict(reg.kernel.m.get("purity") or {})
    reg.kernel.m["purity"]["targets"] = ["cause_bad.py"]
    reg.kernel.m["purity"]["forbidden_words"] = ["湖南"]
    monkeypatch.setattr(cp, "service_root", lambda: tmp_path)
    hits = cp.purity_violations(reg)
    assert len(hits) == 1
    assert "湖南" in hits[0] and "cause_bad.py:1" in hits[0]


def test_损坏的包被记录为错误而不中断加载(tmp_path):
    d = tmp_path / "zz-broken"
    d.mkdir()
    (d / "pack.json").write_text("{ 这不是 JSON", encoding="utf-8")
    reg = cp.Registry([tmp_path])
    assert reg.packs == {}
    assert len(reg.errors) == 1
    assert "解析失败" in reg.errors[0]


def test_default_registry进程内缓存():
    a = cp.default_registry()
    assert a is cp.default_registry()
    b = cp.default_registry(reload=True)
    assert b is not a
    assert cp.default_registry() is b
    assert cp.KERNEL_ID in b.packs


# ---------------------------------------------------------------- 条件匹配

def test_条件匹配_min_max_闭区间与缺值():
    assert cp.cond_match({"annual_rainfall_mm": {"min": 800}}, {"annual_rainfall_mm": 800})[0] is True
    assert cp.cond_match({"annual_rainfall_mm": {"min": 800}}, {"annual_rainfall_mm": 799.9})[0] is False
    assert cp.cond_match({"annual_rainfall_mm": {"max": 200}}, {"annual_rainfall_mm": 200})[0] is True
    assert cp.cond_match({"annual_rainfall_mm": {"max": 200}}, {"annual_rainfall_mm": 200.1})[0] is False
    ok, hits = cp.cond_match({"annual_rainfall_mm": {"min": 400, "max": 800}},
                             {"annual_rainfall_mm": 600})
    assert ok is True and hits == ["annual_rainfall_mm"]
    # 缺值一律不命中（不得把 None 当成 0）
    assert cp.cond_match({"wind_sand_days": {"min": 30}}, {})[0] is False
    assert cp.cond_match({"province": "湖南"}, {"province": None})[0] is False
    # 类型不可比（字符串给了数值区间）→ 不命中而不是抛异常
    assert cp.cond_match({"soil_salt_pct": {"min": 0.3}}, {"soil_salt_pct": "高"})[0] is False


def test_条件匹配_in_not_in_eq():
    assert cp.cond_match({"soil_type": {"in": ["karst", "soft"]}}, {"soil_type": "karst"})[0] is True
    assert cp.cond_match({"soil_type": {"in": ["karst"]}}, {"soil_type": "goaf"})[0] is False
    assert cp.cond_match({"soil_type": {"not_in": ["goaf"]}}, {"soil_type": "karst"})[0] is True
    assert cp.cond_match({"soil_type": {"not_in": ["goaf"]}}, {"soil_type": "goaf"})[0] is False
    assert cp.cond_match({"country": {"eq": "CN"}}, {"country": "CN"})[0] is True
    # 标量简写等价于 eq
    assert cp.cond_match({"country": "CN"}, {"country": "CN"})[0] is True
    assert cp.cond_match({"country": "CN"}, {"country": "QA"})[0] is False


def test_条件匹配_列表any_of_climate_type与overlays():
    ok, hits = cp.cond_match({"climate_type": ["湿润多雨区", "半湿润过渡区"]},
                             {"climate_type": ["季节性冻融区", "半湿润过渡区"]})
    assert ok is True and hits == ["climate_type"]
    assert cp.cond_match({"climate_type": ["干旱高温沙漠区"]},
                         {"climate_type": ["湿润多雨区"]})[0] is False
    # facts 里是字符串时按"在名单内"判断
    assert cp.cond_match({"climate_type": ["湿润多雨区"]}, {"climate_type": "湿润多雨区"})[0] is True
    assert cp.cond_match({"climate_type": ["湿润多雨区"]}, {"climate_type": "干旱高温沙漠区"})[0] is False
    assert cp.cond_match({"overlays": ["风沙"]}, {"overlays": ["风沙", "大温差"]})[0] is True
    assert cp.cond_match({"overlays": ["风沙"]}, {"overlays": []})[0] is False


def test_条件匹配_空条件恒真与or子条件():
    assert cp.cond_match({}, {"任意": 1}) == (True, [])
    # or 块内「任一命中即可」，与块外的键仍是 AND 关系（与内核 sabkha 特征写法一致）
    cond = {"soil_type": {"in": ["sabkha"]}, "or": {"groundwater_depth_m": {"max": 2}}}
    assert cp.cond_match(cond, {"soil_type": "sabkha", "groundwater_depth_m": 1.5})[0] is True
    assert cp.cond_match(cond, {"groundwater_depth_m": 1.5})[0] is False
    assert cp.cond_match({"or": {"a": 1, "b": 2}}, {"b": 2})[0] is True
    assert cp.cond_match({"or": {"a": 1, "b": 2}}, {"c": 3})[0] is False


def test_kernel_compatible区间判断():
    assert cp.kernel_compatible("") is True                 # 不写即兼容
    assert cp.kernel_compatible(">=3.0 <4") is True         # 内核 3.0.0 + 包要求的常规写法
    assert cp.kernel_compatible(">=3.0 <4", "3.9") is True
    assert cp.kernel_compatible(">=3.0 <4", "4.0") is False
    assert cp.kernel_compatible(">=3.0", "2.9") is False
    assert cp.kernel_compatible(">=3.0", "3.0") is True
    assert cp.kernel_compatible(">3.0", "3.0") is False
    assert cp.kernel_compatible("<4", "3.9") is True
    assert cp.kernel_compatible("<4", "4.1") is False
    assert cp.kernel_compatible(">=3.0 <=3.9", "3.9") is True
    assert cp.kernel_compatible("==3.0", "3.0") is True
    assert cp.kernel_compatible("==3.0", "3.1") is False
    # 无法解析的片段被忽略（不得因此误判为不兼容）
    assert cp.kernel_compatible("非版本串") is True


# ---------------------------------------------------------------- 选包

def test_内核恒定生效且未绑定的地区包按applies_when自动匹配():
    reg = cp.Registry([PACKS_DIR])
    packs, rejected = cp.select(reg, {}, None)
    assert ids(packs) == [cp.KERNEL_ID]          # 无区域事实 → 只有内核
    assert rejected == []

    facts = {"country": "CN", "province": "湖南", "climate_type": ["湿润多雨区"]}
    packs, rejected = cp.select(reg, facts, None)
    got = ids(packs)
    assert cp.KERNEL_ID in got                    # 内核恒定生效
    assert "hunan" in got and "cn-holiday" in got   # 都命中 applies_when → 并集加载
    assert "qa-holiday" not in got                  # country=QA 不命中
    assert rejected == []


def test_选包排序把内核排在最前_地区包可覆盖内核默认():
    """排序键 `(p.kind != "kernel", p.priority, p.id)`：内核最先合并，其后按 priority 升序 →
    后者覆盖前者，符合「实测数据 > 包校准值 > **内核默认**」。
    （2026-09-17 修复：此前写成 `p.kind == "kernel"`，因 False < True 把内核排到末位，
    会让内核默认值反过来覆盖地区包校准值。）"""
    reg = cp.Registry([PACKS_DIR])
    facts = {"country": "CN", "province": "湖南", "climate_type": ["湿润多雨区"]}
    packs, _ = cp.select(reg, facts, None)
    assert packs[0].kind == "kernel"
    assert ids(packs) == ["_kernel", "cn-holiday", "hunan"]
    hunan_i = next(i for i, p in enumerate(packs) if p.id == "hunan")
    cn_i = next(i for i, p in enumerate(packs) if p.id == "cn-holiday")
    assert hunan_i > cn_i          # 高 priority 后合并 → 生效


def test_显式绑定的包不再要求applies_when命中(demo_registry):
    facts = {"country": "CN", "climate_type": ["湿润多雨区"]}      # demo-x 的 applies_when 不命中
    packs, _ = cp.select(demo_registry, facts, None)
    assert "demo-x" not in ids(packs)

    packs, rejected = cp.select(demo_registry, facts, ["demo-x"])  # 绑定即意图
    assert "demo-x" in ids(packs)
    assert cp.KERNEL_ID in ids(packs)
    assert rejected == []

    merged = cp.merge(packs)                                       # 绑定后包内容确实生效
    assert merged["profile"]["annual_rainfall_mm"] == 75
    assert "demo-x@1.0.0" in [r["source"] for r in merged["resolution"]]


def test_forbidden_when命中即拒绝_显式绑定也不例外(tmp_path):
    make_pack(tmp_path, "zz-forbidden",
              manifest_extra={"forbidden_when": {"province": "湖南"},
                              "applies_when": {"country": "CN"}})
    reg = registry_with(tmp_path)
    facts = {"country": "CN", "province": "湖南"}

    packs, rejected = cp.select(reg, facts, ["zz-forbidden"])
    assert "zz-forbidden" not in ids(packs)
    assert len(rejected) == 1
    assert "forbidden_when 命中" in rejected[0]["reason"]
    assert rejected[0]["pack"] == "zz-forbidden@1.0.0"

    packs, rejected = cp.select(reg, facts, None)      # 自动匹配同样被拒
    assert "zz-forbidden" not in ids(packs)
    assert any("forbidden_when" in r["reason"] for r in rejected)

    # facts 为空时不触发护栏（无区域事实可比，不会误杀）
    packs, rejected = cp.select(reg, {}, ["zz-forbidden"])
    assert "zz-forbidden" in ids(packs)


def test_kernel_compat不兼容的包被拒绝(tmp_path):
    make_pack(tmp_path, "zz-future", manifest_extra={"kernel_compat": ">=9.0"})
    reg = registry_with(tmp_path)
    packs, rejected = cp.select(reg, {"country": "CN"}, ["zz-future"])
    assert "zz-future" not in ids(packs)
    assert len(rejected) == 1
    assert "kernel_compat" in rejected[0]["reason"]


def test_依赖包parents自动带出():
    reg = cp.Registry()
    facts = {"country": "CN", "province": "湖南", "climate_type": ["湿润多雨区"]}
    packs, _ = cp.select(reg, facts, ["hunan"])
    got = ids(packs)
    assert "hunan" in got
    assert "cn-holiday" in got            # hunan.parents 带出的日历包

    merged = cp.merge(packs)              # 依赖包的内容确实进入合并结果
    assert merged["holidays"].get("calendars")


def test_依赖包缺失记入rejected(tmp_path):
    make_pack(tmp_path, "zz-needy", manifest_extra={"parents": ["not-exist-pack"]})
    reg = registry_with(tmp_path)
    packs, rejected = cp.select(reg, {}, ["zz-needy"])
    assert "zz-needy" in ids(packs)
    assert any("依赖包缺失" in r["reason"] and "not-exist-pack" in r["reason"] for r in rejected)


# ---------------------------------------------------------------- 合并

def test_merge字段级覆盖与冲突留痕(tmp_path):
    low = make_pack(tmp_path, "zz-low", priority=100, profile={"annual_rainfall_mm": 400})
    high = make_pack(tmp_path, "zz-high", priority=200, profile={"annual_rainfall_mm": 75})
    kernel = cp.Registry().kernel
    merged = cp.merge([kernel, low, high])           # 升序传入 → 后者覆盖前者

    assert merged["profile"]["annual_rainfall_mm"] == 75
    res = [r for r in merged["resolution"] if r["field"] == "profile.annual_rainfall_mm"]
    # 首次赋值不算冲突（不写留痕）；被更高 priority 覆盖时才写一条
    assert [r["value"] for r in res] == [75]
    assert res[-1]["source"] == "zz-high@1.0.0"
    assert "覆盖前值 400" in res[-1]["note"]
    # 包内 {"value":..., "source":...} 写法：取名值 + 用包自带的 source 当留痕说明
    vpack = make_pack(tmp_path, "zz-value", priority=50,
                      profile={"annual_rainfall_mm": {"value": 318.0, "source": "本地实测 2015-2024"}})
    m2 = cp.merge([cp.Registry().kernel, vpack])
    assert m2["profile"]["annual_rainfall_mm"] == 318.0
    r2 = [r for r in m2["resolution"] if r["field"] == "profile.annual_rainfall_mm"]
    assert r2[0]["note"] == "本地实测 2015-2024"
    assert r2[0]["source"] == "zz-value@1.0.0"


def test_merge矩阵格子级patch不整表替换(demo_registry):
    packs, _ = cp.select(demo_registry, {}, ["demo-x"])
    merged = cp.merge(packs)
    patch = merged["matrix_patch"]

    assert patch["横向裂缝"]["low_temp"] == "弱"          # 格子被覆盖
    assert patch["横向裂缝"]["diurnal_range"] == "决定"
    assert "纵向裂缝" not in patch                        # 只写差异，不是整表替换
    assert set(patch) == {"横向裂缝", "块状裂缝", "坑槽"}
    # 内核原表未被改动
    cells = demo_registry.kernel.doc("variable_rules")["matrix"]["cells"]
    assert cells["横向裂缝"]["low_temp"] == "决定"
    assert any(r["field"] == "matrix.横向裂缝.low_temp" and r["note"] == "格子级覆盖"
               for r in merged["resolution"])


def test_merge矩阵格子级patch按优先级后者胜(tmp_path):
    low = make_pack(tmp_path, "zz-low", priority=100, matrix={"横向裂缝": {"low_temp": "中"}})
    high = make_pack(tmp_path, "zz-high", priority=200, matrix={"横向裂缝": {"low_temp": "弱"}})
    merged = cp.merge([cp.Registry().kernel, low, high])
    assert merged["matrix_patch"]["横向裂缝"]["low_temp"] == "弱"
    assert [r["field"] for r in merged["resolution"]].count("matrix.横向裂缝.low_temp") == 2


def test_merge收集叠加特征验证建议与依赖数据(demo_registry):
    packs, _ = cp.select(demo_registry, {}, ["demo-x"])
    merged = cp.merge(packs)
    assert merged["overlays"] and all(ov.get("_pack") == "demo-x@1.0.0" for ov in merged["overlays"])
    assert merged["verification"]
    assert merged["geology"]
    assert merged["requires_data"] == ["rainfall", "temperature"]
    assert cp.pack_block(packs, merged, {"climate_type": "干旱高温沙漠区", "analysis_paradigm": "干旱区范式"},
                         {"cells": merged["matrix_patch"]}).startswith("【区域知识包（本次生效）】")


# ---------------------------------------------------------------- 日历

def test_holiday_overlay摊平真日历年与调休补班():
    reg = cp.Registry()
    packs, rejected = cp.select(reg, {"country": "CN"}, ["cn-holiday"])
    assert rejected == []
    cal = cp.holiday_overlay(cp.merge(packs))

    spring = cal["2026-02-15"]
    assert spring["is_holiday"] is True
    assert spring["holiday_name"] == "春节"
    assert spring["is_free_toll"] is True
    assert spring["holiday_days"] == 9
    assert spring["traffic_level"] == "高"
    assert spring["source"] == "pack"
    assert cal["2026-02-20"]["holiday_name"] == "春节"      # 假期中间日也摊平
    assert cal["2026-02-23"]["holiday_name"] == "春节"      # 末日含在内

    makeup = cal["2026-02-14"]                             # 调休补班日：不是假期但是通勤高峰
    assert makeup["is_holiday"] is False
    assert makeup["holiday_name"] == "调休补班日"
    assert makeup["is_free_toll"] is False
    assert makeup["traffic_level"] == "高"
    assert makeup["source"] == "pack"


def test_holiday_overlay_依赖包的日历也生效():
    reg = cp.Registry()
    facts = {"country": "CN", "province": "湖南", "climate_type": ["湿润多雨区"]}
    packs, _ = cp.select(reg, facts, ["hunan"])            # 只绑 hunan，日历来自 parents
    cal = cp.holiday_overlay(cp.merge(packs))
    assert cal["2026-10-01"]["holiday_name"] == "国庆节"
    assert cal["2026-10-07"]["is_free_toll"] is True


def test_holiday_overlay_边界与脏数据():
    merged = {"holidays": {"calendars": {"2026": [
        {"name": "单日", "start": "2026-03-01"},                    # 缺 end → 只摊 1 天
        {"name": "缺起止", "end": "2026-03-05"},                    # 缺 start → 跳过
        {"name": "坏日期", "start": "2026-13-40", "end": "2026-13-41"},
    ]}, "makeup_workdays": ["2026-03-01", "2026-04-01"]}}
    cal = cp.holiday_overlay(merged)
    assert cal["2026-03-01"]["is_holiday"] is False             # 调休补班覆盖同日假期
    assert cal["2026-03-01"]["holiday_name"] == "调休补班日"
    assert cal["2026-04-01"]["holiday_name"] == "调休补班日"
    assert "2026-03-05" not in cal
    assert all(not k.startswith("2026-13") for k in cal)
    assert cp.holiday_overlay({}) == {}
    assert cp.holiday_overlay(None) == {}


def test_holiday_notes非空且覆盖节律要点():
    reg = cp.Registry()
    packs, _ = cp.select(reg, {"country": "CN"}, ["cn-holiday"])
    notes = cp.holiday_notes(cp.merge(packs))
    assert notes
    assert all(isinstance(n, str) and n.strip() for n in notes)
    assert any("节前1-3天" in n for n in notes)                  # windows（dict → 展开）
    assert any("调休补班日" in n for n in notes)                 # load_rhythm（dict → 展开）
    assert any("不得预设为『加剧』" in n for n in notes)          # notes（list → 原样保留）
    assert cp.holiday_notes({}) == []
