# -*- coding: utf-8 -*-
"""节假日与荷载分析（v3 §3.4.6 改造项 · 内核机制）

三件事：
  ① **三个窗口**分别统计病害增量（节前 1~3 天 / 假期内 / 节后 3~7 天），不再只标"是否在假期内"；
  ② **效应方向由数据判定**（加剧／减缓／无显著影响／数据不足）——**不得预设为"加剧"**：
     货运停摆期（春节、斋月）荷载型病害可能放缓；
  ③ **共线性控制**：按"有降雨日／无降雨日"分层复核，避免把季节/降雨效应误判为节假日荷载效应。

数据缺口如实声明：无车型构成、无分时段车流时给出精度限制说明（不臆造精度）。
"""
from __future__ import annotations

from datetime import date, timedelta

WINDOWS = {"节前1-3天": (-3, -1), "假期内": (0, 0), "节后3-7天": (3, 7)}


def _d(x) -> date | None:
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)[:10])
    except Exception:  # noqa: BLE001
        return None


def analyze(days: list[date], counts: dict, timeline: dict, holiday_rows: list[dict]) -> dict:
    """days/counts：逐日序列；timeline：{day: {is_holiday, holiday_name, traffic_level, rainfall_mm, ...}}"""
    total_days = len(days) or 1
    mean_all = (sum(counts.get(d, 0) for d in days) / total_days) if days else 0.0

    # 假期区块（同一 holiday_name 连续日期视为一段）
    blocks: list[dict] = []
    cur: dict | None = None
    for d in sorted(days):
        t = timeline.get(d) or {}
        name = t.get("holiday_name") if t.get("is_holiday") else None
        if name:
            if cur and cur["name"] == name and (d - cur["end"]).days <= 1:
                cur["end"] = d
                cur["days"].append(d)
            else:
                if cur:
                    blocks.append(cur)
                cur = {"name": name, "start": d, "end": d, "days": [d]}
        elif cur:
            blocks.append(cur)
            cur = None
    if cur:
        blocks.append(cur)

    if not blocks:
        return {
            "holidays_in_window": [], "window": "无", "traffic_composition": "未知",
            "toll_free": False, "truck_ban_applied": False,
            "effect_direction": "无", "effect_type": "无", "affect_diseases": [],
            "evidence": "分析窗口内无节假日记录，节假日荷载方向不参与判断",
            "collinearity_control": "不适用（窗口内无节假日）",
            "note": "节假日日历缺失或窗口内无假期；若确有假期请补充日历数据",
            "window_means": {},
        }

    # 三窗口日均增量（对全部假期区块汇总）
    win_stats = {k: {"days": [], "inc": [], "rain": [], "norain": []} for k in WINDOWS}
    for b in blocks:
        for wname, (lo, hi) in WINDOWS.items():
            if wname == "假期内":
                ds = list(b["days"])
            elif lo < 0:                       # 节前 1~3 天
                ds = [b["start"] - timedelta(days=k) for k in range(abs(lo), 0, -1)]
            else:                              # 节后 3~7 天
                ds = [b["end"] + timedelta(days=k) for k in range(1, hi + 1)]
                ds = [b["end"] + timedelta(days=k) for k in range(1, hi + 1)]
            for d in ds:
                if d not in counts and d not in timeline:
                    continue
                inc = float(counts.get(d, 0))
                win_stats[wname]["days"].append(d)
                win_stats[wname]["inc"].append(inc)
                is_rain = bool((timeline.get(d) or {}).get("rainfall_mm"))
                win_stats[wname]["rain" if is_rain else "norain"].append(inc)

    means = {}
    for wname, s in win_stats.items():
        means[wname] = round(sum(s["inc"]) / len(s["inc"]), 3) if s["inc"] else None

    base = round(mean_all, 3)
    ratios = {k: (round(v / base, 2) if (v is not None and base > 0) else None) for k, v in means.items()}
    valid = {k: v for k, v in means.items() if v is not None}

    peak_win, peak_val, direction = "无", None, "无显著影响"
    if not valid or base <= 0:
        direction = "数据不足"
    else:
        peak_win = max(valid, key=lambda k: valid[k])
        peak_val = valid[peak_win]
        r = peak_val / base
        if r >= 1.2:
            direction = "加剧"
        elif r <= 0.8:
            direction = "减缓"
        else:
            direction = "无显著影响"

    # 共线性控制（有雨/无雨分层）
    strat = ""
    if peak_win in win_stats:
        rain_v = win_stats[peak_win]["rain"]
        norain_v = win_stats[peak_win]["norain"]
        mr = (sum(rain_v) / len(rain_v)) if rain_v else None
        mn = (sum(norain_v) / len(norain_v)) if norain_v else None
        if mr is not None and mn is not None:
            both = "两层都高于基线" if (mr > base and mn > base) else "并非两层都高于基线"
            strat = (f"已按有雨/无雨分层复核：{peak_win} 内有雨日均值 {round(mr, 2)}、无雨日均值 {round(mn, 2)}，"
                     f"基线 {base} → {both}")
            if direction == "加剧" and not (mr > base and mn > base):
                direction = "无显著影响"
        else:
            strat = f"分层样本不足（有雨 {len(rain_v)} 天 / 无雨 {len(norain_v)} 天），效应方向仅供参考"

    toll_free = any(bool((timeline.get(d) or {}).get("is_free_toll")) for b in blocks for d in b["days"])
    levels = sorted({str((timeline.get(d) or {}).get("traffic_level") or "")
                     for b in blocks for d in b["days"]} - {""})
    composition = "未知"

    evidence = (f"假期区块 {len(blocks)} 段（{'、'.join(b['name'] for b in blocks[:6])}）；"
                f"三窗口日均增量：节前 {means.get('节前1-3天')}／假期内 {means.get('假期内')}／"
                f"节后 {means.get('节后3-7天')}，基线日均 {base}；峰值窗口={peak_win}"
                + (f"（比值 {ratios.get(peak_win)}）" if ratios.get(peak_win) else ""))

    notes = ["缺车型构成与分时段车流数据 → 无法区分客车/货车主导，也无法做『高温—重载时段重叠』分析（精度限制）"]
    if levels:
        notes.append(f"假期车流等级（粗粒度）：{'、'.join(levels)}")

    return {
        "holidays_in_window": [b["name"] for b in blocks],
        "window": peak_win if direction in ("加剧", "减缓") else "无",
        "traffic_composition": composition,
        "toll_free": toll_free,
        "truck_ban_applied": False,
        "effect_direction": direction,
        "effect_type": "总量激增型" if direction == "加剧" else ("无" if direction in ("无", "数据不足") else "结构改变型"),
        "affect_diseases": [],
        "evidence": evidence,
        "collinearity_control": strat or "未做分层（样本不足）",
        "note": "；".join(notes),
        "window_means": means,
        "baseline_daily": base,
        "window_ratios": ratios,
        "holiday_blocks": [{"name": b["name"], "start": b["start"].isoformat(), "end": b["end"].isoformat()}
                           for b in blocks],
    }
