# -*- coding: utf-8 -*-
"""区域判定引擎（v3 第零步 · 内核能力）

职责：**从数据自动判定**气候类型与叠加特征，据此选择分析范式、阈值体系与可用判据集；
关键指标缺失时降级为"低置信度 + 请求人工指定"，不得臆测。

判定优先级（内核 regions.json 的 priority_rules，与 v3 §3.2.1 一致）：
  1 冻融 ≥30 次（叠加）→ 2 干旱+极端高温 → 3 干旱+非极端高温 → 4 半干旱+大温差 → 5 降雨主导 → 6 半湿润过渡

数据来源优先级：**实测数据 > 地区包校准值 > 无**（v3 §二 规则 3：以数据判定为准，
与本地知识包不一致时须在结论中说明）。所有取值都带来源留痕（data / pack:<id> / manual）。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from app.services import cause_pack

REQUIRED_KEYS = ("annual_rainfall_mm", "annual_rain_days", "summer_mean_max_temp_c",
                 "mean_diurnal_range_c", "annual_freeze_thaw_cycles")

# 各范式必需的数据类别（v3 §3.2.5 数据可得性清单）
PARADIGM_DATA_KEYS = {
    "humid_quantile": {
        "rainfall": "降雨序列", "temperature": "气温序列", "humidity": "年相对湿度",
        "holiday": "节假日日历与车流等级", "maintenance": "养护记录", "geology": "地质/特殊土资料",
    },
    "arid_event": {
        "rainfall": "降雨序列（事件型）", "temperature": "气温序列", "diurnal_range": "昼夜温差",
        "humidity": "相对湿度/结露", "wind_sand": "风沙/风速", "geology": "土壤化学/地下水位",
        "utility_records": "管网与施工档案", "hourly_traffic": "分时段车流与车型构成",
        "holiday": "节假日日历与车流等级",
    },
}


# ---------------------------------------------------------------- 指标计算

def _d(x) -> date | None:
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)[:10])
    except Exception:  # noqa: BLE001
        return None


def metrics_from_weather(rows: list[dict]) -> dict:
    """从逐日气象序列算出区域判定所需的年指标（有几年算几年，年限会一并返回）。

    除 5 个判定必需指标外，还输出 v3 要求的辅助指标（湿度、昼夜温差、沙尘、路表极值、
    累积降雨/蒸发、降雨事件统计）——**有列则算，无列则不出**（缺失由 data_availability 声明）。
    """
    if not rows:
        return {}
    by_year: dict[int, list[dict]] = defaultdict(list)
    by_month: dict[tuple, list[float]] = defaultdict(list)
    by_month_min: dict[tuple, list[float]] = defaultdict(list)
    by_month_hum: dict[int, list[float]] = defaultdict(list)
    diurnal: list[float] = []
    tmax_all: list[float] = []
    road_all: list[float] = []
    hum_all: list[float] = []
    evap_all: list[float] = []
    dew_days = hot_road_days = large_diurnal = strong_diurnal = 0

    for r in rows:
        dt = _d(r.get("day"))
        if dt is None:
            continue
        by_year[dt.year].append(r)
        tmax, tmin = r.get("tmax"), r.get("tmin")
        dr = r.get("diurnal_range")
        if dr is None and tmax is not None and tmin is not None:
            dr = float(tmax) - float(tmin)
        if tmax is not None and tmin is not None:
            diurnal.append(float(dr or 0))
            by_month[(dt.year, dt.month)].append(float(tmax))
            by_month_min[(dt.year, dt.month)].append(float(tmin))
        if tmax is not None:
            tmax_all.append(float(tmax))
        if r.get("humidity_avg") is not None:
            hum_all.append(float(r["humidity_avg"]))
            if dt.month in (6, 7, 8):
                by_month_hum[dt.month].append(float(r["humidity_avg"]))
        if r.get("road_temp_max") is not None:
            road_all.append(float(r["road_temp_max"]))
            if float(r["road_temp_max"]) > 70:
                hot_road_days += 1
        if r.get("is_dew"):
            dew_days += 1
        if dr is not None:
            if float(dr) > 20:
                large_diurnal += 1
            if float(dr) > 25:
                strong_diurnal += 1
        if r.get("evaporation_mm") is not None:
            evap_all.append(float(r["evaporation_mm"]))

    if not by_year:
        return {}
    rain_sums, rain_days, ft_days, dust_days = [], [], [], []
    for _y, rs in by_year.items():
        rain_sums.append(sum(float(x.get("rainfall_mm") or 0) for x in rs))
        rain_days.append(sum(1 for x in rs if (x.get("rainfall_mm") or 0) >= 0.1 or x.get("is_rain")))
        ft_days.append(sum(1 for x in rs if x.get("is_freeze_thaw")))
        dust_days.append(sum(1 for x in rs if x.get("is_dust_day")))
    n = len(by_year)
    months = sorted(by_month.keys())
    out = {
        "annual_rainfall_mm": round(sum(rain_sums) / n, 1),
        "annual_rain_days": round(sum(rain_days) / n, 1),
        "summer_mean_max_temp_c": round(max((sum(v) / len(v)) for v in by_month.values()), 1) if by_month else None,
        "mean_diurnal_range_c": round(sum(diurnal) / len(diurnal), 1) if diurnal else None,
        "annual_freeze_thaw_cycles": round(sum(ft_days) / n, 1),
        "extreme_max_temp_c": round(max(tmax_all), 1) if tmax_all else None,
        "coldest_month_temp_c": round(min((sum(v) / len(v)) for v in by_month_min.values()), 1)
        if by_month_min else None,
        "_years": n,
        "_first_month": str(months[0]) if months else "",
        "_last_month": str(months[-1]) if months else "",
    }
    if hum_all:
        out["annual_humidity_pct"] = round(sum(hum_all) / len(hum_all), 1)
    if by_month_hum:
        out["summer_humidity_pct"] = round(
            sum(sum(v) / len(v) for v in by_month_hum.values()) / len(by_month_hum), 1)
    if any(x.get("is_dust_day") is not None for x in rows):
        out["wind_sand_days"] = round(sum(dust_days) / n, 1)
    if road_all:
        out["pavement_max_temp_c"] = round(max(road_all), 1)
        out["extreme_hot_road_days"] = round(hot_road_days / n, 1)
    if any(r.get("is_dew") is not None for r in rows):
        out["dew_days"] = round(dew_days / n, 1)
    if any(r.get("is_large_diurnal") is not None for r in rows):
        out["large_diurnal_days"] = round(large_diurnal / n, 1)
        out["strong_diurnal_days"] = round(strong_diurnal / n, 1)
    if evap_all:
        out["annual_evaporation_mm"] = round(sum(evap_all) / n, 1)
    events = {r.get("rain_event_id") for r in rows if r.get("rain_event_id")}
    if events:
        out["rain_events_total"] = len(events)
        out["rain_events_per_year"] = round(len(events) / n, 1)
        out["max_event_rainfall_mm"] = round(
            max((float(r.get("event_rainfall_mm") or 0) for r in rows), default=0), 1)
    return {k: v for k, v in out.items() if v is not None or k.startswith("_")}


# ---------------------------------------------------------------- 判定

def _metric_sources(data_metrics: dict, pack_metrics: dict, manual: dict,
                    prefer_data: bool = True) -> tuple[dict, dict]:
    """合成区域指标，返回 (metrics, 每项来源)。

    优先级：**人工指定 > 实测数据 > 包校准值**；
    特例：数据是 **mock/合成** 时（`prefer_data=False`）**不得压过真实地区判据** →
    改为「人工 > 包校准值 > mock 数据」，并保留来源留痕（避免拿演示数据当真）。
    """
    if prefer_data:
        layers = [("pack", pack_metrics), ("data", data_metrics), ("manual", manual)]
    else:
        layers = [("data", data_metrics), ("pack", pack_metrics), ("manual", manual)]
    metrics: dict = {}
    sources: dict = {}
    for tag, src in layers:
        for k, v in (src or {}).items():
            if k.startswith("_"):
                continue
            if v is not None:
                metrics[k] = v
                sources[k] = tag
    for k in ("_years", "_first_month", "_last_month"):
        if (data_metrics or {}).get(k):
            metrics[k] = data_metrics[k]
    return metrics, sources


def _eval_when(cond: dict, metrics: dict) -> bool:
    ok, _ = cause_pack.cond_match(cond, metrics)
    return ok


def detect(data_metrics: dict, packs: list[cause_pack.Pack], merged: dict,
           data_availability: dict | None = None, manual: dict | None = None,
           facts_extra: dict | None = None, data_source: str = "real") -> dict:
    """区域判定主函数 → 返回 v3 §5.1 的 region_profile

    data_source='mock' 时：**mock 数据不得压过包的本地校准值**（改为包优先），
    并在 note 中声明，避免拿演示数据覆盖真实地区判据。
    """
    kernel = packs[0] if packs else None
    for p in packs:
        if p.kind == "kernel":
            kernel = p
            break
    regions_doc = (kernel.doc("regions") if kernel else {}) or {}
    region_packs = [p for p in packs if p.kind != "kernel"]

    prefer_data = str(data_source or "real").lower() != "mock"
    metrics, sources = _metric_sources(data_metrics, merged.get("profile") or {}, manual or {},
                                       prefer_data=prefer_data)
    present = {k: (metrics.get(k) is not None) for k in REQUIRED_KEYS}
    years = int(metrics.get("_years") or 0)

    # ① 基础气候类型（可多重命中）
    hits: list[str] = []
    for ct in regions_doc.get("climate_types") or []:
        primary = ct.get("primary_keys") or list((ct.get("when") or {}).keys())
        for k in primary:
            sub = (ct.get("when") or {}).get(k)
            if sub is not None and cause_pack.cond_match({k: sub}, metrics)[0]:
                hits.append(ct["name"])
                break

    # ② 主控变量：按优先级表（允许叠加）
    rules_hit: list[str] = []
    main_controls: list[str] = []
    for rule in sorted(regions_doc.get("priority_rules") or [], key=lambda r: r.get("order", 99)):
        if _eval_when(rule.get("when") or {}, metrics):
            rules_hit.append(f"[{rule.get('order')}] {rule.get('name')}")
            for mc in rule.get("main_controls") or []:
                if mc not in main_controls:
                    main_controls.append(mc)
    if not hits:
        # 无类型命中 → 用主控变量兜底推断范式
        for ct in regions_doc.get("climate_types") or []:
            if set(ct.get("main_controls") or []) & set(main_controls):
                hits.append(ct["name"])
                break

    # ③ 叠加特征（内核 + 地区包）
    facts = {"climate_type": hits, "overlays": [], **(facts_extra or {}), **metrics}
    overlays: list[str] = []
    overlay_evidence: list[dict] = []
    for ov in (regions_doc.get("overlay_features") or []) + list(merged.get("overlays") or []):
        hit, keys = cause_pack.cond_match(ov.get("when") or {}, facts)
        if not hit:
            continue
        name = ov.get("name") or ov.get("id")
        if name in overlays:
            continue
        overlays.append(name)
        overlay_evidence.append({"name": name, "fields": keys, "impact": ov.get("impact", ""),
                                 "pack": ov.get("_pack", kernel.label() if kernel else "")})

    # ④ 判定置信度（v3 §3.2.1(4)）
    n_present = sum(1 for v in present.values() if v)
    key_weather = present["annual_rainfall_mm"] and (present["summer_mean_max_temp_c"]
                                                     or present["mean_diurnal_range_c"])
    if n_present == len(REQUIRED_KEYS) and years >= 10:
        conf = "高"
    elif key_weather and n_present >= 3:
        conf = "中"
    else:
        conf = "低"

    # ⑤ 分析范式
    paradigm_id = "humid_quantile"
    for ct in regions_doc.get("climate_types") or []:
        if ct["name"] in hits:
            paradigm_id = ct.get("paradigm") or paradigm_id
            break
    else:
        if any(mc in ("温度", "温差", "地质") for mc in main_controls) and not present["annual_rainfall_mm"]:
            paradigm_id = "arid_event"
    paradigm = (regions_doc.get("paradigms") or {}).get(paradigm_id, {})

    # ⑥ 阈值体系与校准说明（含"实测 vs 包校准值"冲突留痕，v3 §二 规则 3）
    conflicts = []
    for k, pv in (merged.get("profile") or {}).items():
        if sources.get(k) == "data" and pv is not None:
            try:
                if abs(float(metrics.get(k)) - float(pv)) > max(1.0, abs(float(pv)) * 0.2):
                    conflicts.append(f"{k}：实测 {metrics.get(k)} vs 包校准值 {pv}")
            except (TypeError, ValueError):
                continue
    if merged.get("resolution"):
        calib = "；".join(f"{r['field']}={r['value']}（{r['source']}）" for r in merged["resolution"][:6])
    else:
        calib = "未做本地校准（使用内核通用阈值）"
    if conflicts:
        calib += "｜**与包校准值冲突（以实测数据为准）**：" + "；".join(conflicts[:5])
    if paradigm_id == "arid_event":
        th = ("干旱区范式：降雨改用**事件型**（单次降雨 ≥20mm 起算，事件前后 T=7/14/30 天对比），"
              "不适用分位数；温度用连续序列分位；必须纳入昼夜温差与湿度")
    else:
        th = ("湿润区范式：强降雨按**本区域历史分位数**（P90 触发／P95 极端／P99 超强，汛期与非汛期分别计算），"
              "关注滞后 7~21 天")

    # ⑦ 数据可得性清单（按范式）
    da = dict(data_availability or {})
    checklist = []
    for key, label in (PARADIGM_DATA_KEYS.get(paradigm_id) or {}).items():
        ok = bool(da.get(key))
        if key in ("diurnal_range", "humidity", "wind_sand", "geology", "utility_records", "hourly_traffic"):
            ok = bool(da.get(key)) or (metrics.get({"diurnal_range": "mean_diurnal_range_c",
                                                    "humidity": "annual_humidity_pct",
                                                    "wind_sand": "wind_sand_days",
                                                    "geology": "soil_salt_pct"}.get(key, "")) is not None)
        checklist.append({"key": key, "name": label, "available": ok})

    missing = [c["name"] for c in checklist if not c["available"]]
    notes = []
    if conf == "低":
        notes.append("关键指标缺失，判定置信度低 → **请求人工指定区域**，不得臆测")
    if years and years < 10:
        notes.append(f"气象年限仅 {years} 年（<10 年），分位数与滞后结论精度受限")
    if missing:
        notes.append("本范式必需但缺失的数据：" + "、".join(missing))
    if not prefer_data and any(v == "pack" for v in sources.values()):
        notes.append("气象为 **mock（合成）数据** → 已按『mock 不得压过真实地区判据』改用包校准值判定；"
                     "接入真实数据后以实测为准并自动重算")

    # ⑧ 与租户绑定包的匹配留痕
    pack_labels = [p.label() for p in packs]
    geology_notes = (merged.get("geology") or {}).get("summary") or ""

    return {
        "climate_type": hits[0] if hits else "未判定",
        "climate_type_multi": hits,
        "overlay_features": overlays,
        "overlay_evidence": overlay_evidence,
        "determination_inputs": {k: metrics.get(k) for k in list(REQUIRED_KEYS) + [
            "annual_humidity_pct", "summer_humidity_pct", "distance_to_coast_km", "wind_sand_days",
            "soil_salt_pct", "groundwater_depth_m", "free_swell_rate_pct", "liquid_limit_pct",
            "extreme_max_temp_c", "coldest_month_temp_c"] if metrics.get(k) is not None},
        "determination_metric_sources": sources,
        "determination_years": years,
        "determination_rules_hit": rules_hit,
        "determination_confidence": conf,
        "main_controls": main_controls,
        "geology_notes": geology_notes,
        "analysis_paradigm": paradigm.get("name") or paradigm_id,
        "paradigm_id": paradigm_id,
        "rainfall_method": paradigm.get("rainfall_method", "quantile"),
        "region_package": "、".join(pack_labels),
        "region_pack_ids": [p.id for p in region_packs],
        "threshold_system": th,
        "calibration_note": calib,
        "data_checklist": checklist,
        "data_missing": missing,
        "note": "；".join(notes),
    }


def detect_for_features(feat: dict, tenant_packs: list[str] | None = None,
                        manual: dict | None = None, weather_rows: list[dict] | None = None,
                        facts_extra: dict | None = None,
                        registry: cause_pack.Registry | None = None) -> tuple[dict, dict, list[cause_pack.Pack]]:
    """给特征包用的一站式入口：算指标 → 选包 → 合并 → 判定。
    返回 (region_profile, merged, selected_packs)。"""
    reg = registry or cause_pack.Registry()
    data_metrics = metrics_from_weather(weather_rows or [])
    # 先按"无区域事实"做一次宽松选择，拿到包的 profile，再判定、必要时用判定结果复核选包
    packs, rejected = cause_pack.select(reg, {"climate_type": []}, tenant_packs)
    merged = cause_pack.merge(packs)
    region = detect(data_metrics, packs, merged,
                    data_availability=feat.get("data_availability") if feat else None,
                    manual=manual, facts_extra=facts_extra)
    region["packs_rejected"] = rejected
    return region, merged, packs
