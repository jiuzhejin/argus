#!/usr/bin/env python3
"""★低位确认 / □多头排列 两个加仓信号的数据画像(探索,不改 scan.py)。

不预设优化方向，纯观察：把每个信号的触发点按多个维度分桶，看哪些条件下
D+5 前瞻收益/胜率明显更好或更差，从而发现潜在优化空间(而非硬套某个条件)。

维度：距MA50 分档 / 当日涨跌 / 距MA100(长期位置) / MA50斜率(趋势方向)
     / MA20斜率 / MA5拐头。

用法:
    .venv/bin/python tools/add_signal_profile.py [--years 2] [--signal low|bull]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scan import ETF_POOL, get_cache_path  # noqa: E402
from backtest_strategy import analyze_hist, _dist_value  # noqa: E402

_CLOSE: dict[str, pd.DataFrame] = {}


def _cache(symbol: str) -> pd.DataFrame:
    if symbol not in _CLOSE:
        df = pd.read_csv(get_cache_path(symbol)).sort_values("date").reset_index(drop=True)
        df["d"] = df["date"].astype(str).str[:10]
        _CLOSE[symbol] = df
    return _CLOSE[symbol]


def today_change(symbol: str, as_of: str) -> float | None:
    df = _cache(symbol)
    idx = df.index[df["d"] == as_of]
    if len(idx) == 0 or idx[0] == 0:
        return None
    i = idx[0]
    prev, cur = float(df["close"].iloc[i - 1]), float(df["close"].iloc[i])
    return (cur - prev) / prev * 100 if prev else None


def ma50_slope(symbol: str, as_of: str) -> float | None:
    """MA50 最近10日斜率%(近似趋势方向)。"""
    df = _cache(symbol)
    idx = df.index[df["d"] == as_of]
    if len(idx) == 0:
        return None
    i = idx[0]
    if i < 60:
        return None
    close = df["close"].astype(float)
    ma50 = close.rolling(50).mean()
    now, past = ma50.iloc[i], ma50.iloc[i - 10]
    return (now - past) / past * 100 if past else None


def fwd_return(symbol: str, as_of: str, k: int) -> float | None:
    df = _cache(symbol)
    idx = df.index[df["d"] == as_of]
    if len(idx) == 0:
        return None
    i = idx[0]
    if i + k >= len(df):
        return None
    base, fut = float(df["close"].iloc[i]), float(df["close"].iloc[i + k])
    return (fut / base - 1) * 100 if base else None


def trading_dates() -> list[str]:
    df = pd.read_csv(get_cache_path("588000"))
    return sorted(df["date"].astype(str).str[:10].unique().tolist())


def bucket_report(rows: pd.DataFrame, col: str, buckets: list, label_fn):
    """按 col 分桶打印 D+5 均值/胜率。"""
    print(f"  -- 按 {col} 分桶 --")
    for lo, hi in buckets:
        sub = rows[(rows[col] >= lo) & (rows[col] < hi)]
        lab = label_fn(lo, hi)
        if len(sub) == 0:
            print(f"    {lab:<18}{'0':>4}")
            continue
        print(f"    {lab:<16}{len(sub):>4}   D+5 {sub['d5'].mean():>+6.2f}% / 胜率 {(sub['d5']>0).mean():>3.0%}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=float, default=2.0)
    ap.add_argument("--signal", choices=["low", "bull", "both"], default="both")
    args = ap.parse_args()

    all_dates = trading_dates()
    start = (pd.Timestamp(all_dates[-1]) - pd.Timedelta(days=int(args.years * 365))).strftime("%Y-%m-%d")
    dates = [d for d in all_dates if d >= start]
    print(f"回测区间: {dates[0]} -> {dates[-1]}  ({len(dates)} 交易日)\n")

    recs = {"★ 低位确认": [], "□ 多头排列": []}
    for date in dates:
        for code, name in ETF_POOL:
            r = analyze_hist(code, name, as_of_date=date)
            st = r.get("状态")
            if st not in recs:
                continue
            price = float(r.get("现价", 0) or 0)
            ma100 = float(r.get("MA100", 0) or 0)
            dist = _dist_value(r.get("距MA50", "0%"))
            chg = today_change(code, date)
            slope = ma50_slope(code, date)
            d5 = fwd_return(code, date, 5)
            if price <= 0 or ma100 <= 0 or chg is None or slope is None or d5 is None:
                continue
            recs[st].append({
                "dist": dist, "chg": chg,
                "distMA100": (price / ma100 - 1) * 100,
                "slope": slope, "d5": d5,
            })

    def profile(st):
        df = pd.DataFrame(recs[st])
        n = len(df)
        print("=" * 60)
        print(f"{st}   总触发 {n}   基线 D+5 {df['d5'].mean():+.2f}% / 胜率 {(df['d5']>0).mean():.0%}")
        print("=" * 60)
        if n == 0:
            return
        bucket_report(df, "dist", [(-99, 2), (2, 5), (5, 10), (10, 99)],
                      lambda l, h: f"距MA50 [{l},{h})")
        bucket_report(df, "chg", [(-99, -1), (-1, 0), (0, 1), (1, 99)],
                      lambda l, h: f"当日涨跌 [{l},{h})")
        bucket_report(df, "distMA100", [(-99, 3), (3, 8), (8, 99)],
                      lambda l, h: f"距MA100 [{l},{h})")
        bucket_report(df, "slope", [(-99, 0), (0, 1), (1, 99)],
                      lambda l, h: f"MA50斜率 [{l},{h})")
        print()

    if args.signal in ("low", "both"):
        profile("★ 低位确认")
    if args.signal in ("bull", "both"):
        profile("□ 多头排列")
    print("解读: 找某维度下某桶 D+5 明显低于/高于基线 → 潜在的过滤或分档优化点。")


if __name__ == "__main__":
    main()
