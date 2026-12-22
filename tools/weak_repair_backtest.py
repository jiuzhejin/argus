#!/usr/bin/env python3
"""回测“强反弹但仍低于 MA50”是否应显示为弱势修复。

只做信号层回测：信号引擎复用 backtest_strategy.analyze_hist，
不修改 scan.py。候选信号必须当前仍为“趋势偏弱”，避免把已有状态
重新解释；前瞻收益使用同一 ETF 后续收盘价。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest_strategy import analyze_hist, load_hist  # noqa: E402
from scan import ETF_POOL  # noqa: E402

_HIST: dict[str, pd.DataFrame] = {}


def hist(code: str) -> pd.DataFrame:
    if code not in _HIST:
        _HIST[code] = load_hist(code)
    return _HIST[code]


def dates_for(code: str) -> list[str]:
    d = hist(code)
    return sorted(d["date"].astype(str).str[:10].unique().tolist())


def fwd(code: str, day: str, n: int) -> float | None:
    d = hist(code)
    days = d["date"].astype(str).str[:10]
    hits = d.index[days == day]
    if len(hits) == 0:
        return None
    i = int(hits[0])
    if i + n >= len(d):
        return None
    return (float(d.iloc[i + n]["close"]) / float(d.iloc[i]["close"]) - 1) * 100


def day_change(code: str, day: str) -> float | None:
    d = hist(code)
    days = d["date"].astype(str).str[:10]
    hits = d.index[days == day]
    if len(hits) == 0 or int(hits[0]) == 0:
        return None
    i = int(hits[0])
    return (float(d.iloc[i]["close"]) / float(d.iloc[i - 1]["close"]) - 1) * 100


def trailing_return(code: str, day: str, n: int) -> float | None:
    d = hist(code)
    days = d["date"].astype(str).str[:10]
    hits = d.index[days == day]
    if len(hits) == 0 or int(hits[0]) < n:
        return None
    i = int(hits[0])
    return (float(d.iloc[i]["close"]) / float(d.iloc[i - n]["close"]) - 1) * 100


def collect(start: str, end: str) -> pd.DataFrame:
    rows: list[dict] = []
    for code, name in ETF_POOL:
        for day in dates_for(code):
            if not start <= day <= end:
                continue
            r = analyze_hist(code, name, day)
            if r.get("状态") != "✗ 趋势偏弱":
                continue
            chg = day_change(code, day)
            ret3 = trailing_return(code, day, 3)
            if chg is None or ret3 is None:
                continue
            price = float(r.get("现价", 0) or 0)
            m5 = float(r.get("MA5", 0) or 0)
            m10 = float(r.get("MA10", 0) or 0)
            m20 = float(r.get("MA20", 0) or 0)
            dist = float(str(r.get("距MA50", "0%")).replace("%", ""))
            rows.append({
                "date": day, "code": code, "name": name, "chg": chg, "ret3": ret3,
                "dist": dist, "vol": float(r.get("量比", 0) or 0),
                "ma5_up": r.get("MA5拐头") == "↑",
                "above_m5_m10": price > m5 and price > m10,
                "above_m20": price > m20,
                "d1": fwd(code, day, 1), "d3": fwd(code, day, 3),
                "d5": fwd(code, day, 5), "d10": fwd(code, day, 10),
            })
    return pd.DataFrame(rows).dropna(subset=["d1", "d3", "d5", "d10"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    args = ap.parse_args()
    all_days = dates_for(ETF_POOL[0][0])
    end = args.end or all_days[-1]
    start = args.start or (pd.Timestamp(end) - pd.Timedelta(days=730)).strftime("%Y-%m-%d")
    df = collect(start, end)
    print(f"区间: {start} -> {end}; 偏弱样本: {len(df)}")

    # 候选1：最小解释——今日明显上涨且收盘重新站上短均线。
    # 候选2：再要求 MA5 拐头向上且站上 MA20，覆盖当前 159755 形态。
    # 候选3：当前已有 weak_repair 的原规则，作为对照。
    candidates = {
        "基线-全部偏弱": df.index >= 0,
        "A-上涨>=3%且站上MA5/10": (df.chg >= 3) & df.above_m5_m10,
        "B-A+MA5上拐+站上MA20": (df.chg >= 3) & df.above_m5_m10 & df.ma5_up & df.above_m20,
        "D-上涨>=2%+MA5上拐+站上MA20": (df.chg >= 2) & df.above_m5_m10 & df.ma5_up & df.above_m20,
        "E-上涨>=1%+MA5上拐+站上MA20": (df.chg >= 1) & df.above_m5_m10 & df.ma5_up & df.above_m20,
        "F-近3日上涨+MA5上拐+站上MA20": (df.ret3 > 0) & df.above_m5_m10 & df.ma5_up & df.above_m20,
        "G-今日>=2%且近3日上涨": (df.chg >= 2) & (df.ret3 > 0) & df.above_m5_m10 & df.ma5_up & df.above_m20,
        "C-现有弱势修复规则": df.above_m5_m10 & ~df.above_m20 & df.ma5_up & (df.chg > 0),
    }

    def show(label: str, mask: pd.Series, frame: pd.DataFrame | None = None) -> None:
        target = df if frame is None else frame
        x = target[mask]
        if x.empty:
            print(f"{label:<28} n=0")
            return
        vals = []
        for col in ("d1", "d3", "d5", "d10"):
            vals.append(f"{col}均值{ x[col].mean():+.2f}% 胜率{(x[col] > 0).mean():.0%}")
        print(f"{label:<28} n={len(x):>4}  " + "  ".join(vals))

    for label, mask in candidates.items():
        show(label, mask)
    print("\n三段样本外(按日期切分):")
    for label, mask in candidates.items():
        print(f"\n{label}")
        for lo, hi in ((start, "2025-11-04"), ("2025-11-05", "2026-05-04"), ("2026-05-05", end)):
            if lo > hi:
                continue
            part = df[(df.date >= lo) & (df.date <= hi)]
            show(f"  {lo}~{hi}", pd.Series(mask, index=df.index).loc[part.index], part)

    print("\n当前 159755:")
    today = df[(df.code == "159755") & (df.date == end)]
    if not today.empty:
        print(today.to_string(index=False))


if __name__ == "__main__":
    main()
