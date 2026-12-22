#!/usr/bin/env python3
"""止盈收紧方向探索:距离门槛 × 连续确认(不改 scan.py)。

病根:现止盈(距MA50>=8~10% + 单日跌破MA5/MA10)触发太早,上涨中被误杀。
本脚本对"高位回落"候选点,按两个维度画像找收紧点:
  维度1 距MA50 分档: 8~10 / 10~15 / 15~20 / >=20  (看多高才是真高位)
  维度2 连续确认  : 单日跌破MA10 vs 连续>=2日收在MA10下 (滤单日假回踩)
口径:止盈=卖出,触发后前瞻【负=卖对(避跌)】【正=卖早(踏空)】,D+5/D+10 跌率越高越该卖。

用法:
    .venv/bin/python tools/take_profit_tighten.py [--years 3] [--start ..] [--end ..]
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
TP_ST = ("□ 多头排列", "- 趋势完好", "▲ 接近支撑", "◆ 趋势跟随")


def _cache(symbol):
    if symbol not in _CLOSE:
        df = pd.read_csv(get_cache_path(symbol)).sort_values("date").reset_index(drop=True)
        df["d"] = df["date"].astype(str).str[:10]
        _CLOSE[symbol] = df
    return _CLOSE[symbol]


def days_below_ma10(symbol, as_of):
    """截至 as_of，连续多少日收盘在 MA10 下方(含当日)。"""
    df = _cache(symbol)
    idx = df.index[df["d"] == as_of]
    if len(idx) == 0:
        return None
    i = idx[0]
    if i < 12:
        return None
    close = df["close"].astype(float)
    ma10 = close.rolling(10).mean()
    cnt = 0
    j = i
    while j >= 0 and pd.notna(ma10.iloc[j]) and close.iloc[j] < ma10.iloc[j]:
        cnt += 1
        j -= 1
    return cnt


def fwd(symbol, as_of, k):
    df = _cache(symbol)
    idx = df.index[df["d"] == as_of]
    if len(idx) == 0:
        return None
    i = idx[0]
    if i + k >= len(df):
        return None
    base, f = float(df["close"].iloc[i]), float(df["close"].iloc[i + k])
    return (f / base - 1) * 100 if base else None


def trading_dates():
    df = pd.read_csv(get_cache_path("588000"))
    return sorted(df["date"].astype(str).str[:10].unique().tolist())


def report(rows, col, buckets, labeler):
    print(f"  -- 按 {col} --")
    for lo, hi in buckets:
        sub = rows[(rows[col] >= lo) & (rows[col] < hi)]
        lab = labeler(lo, hi)
        if len(sub) == 0:
            print(f"    {lab:<20}{'0':>4}")
            continue
        print(f"    {lab:<18}{len(sub):>4}  D+5 {sub['d5'].mean():>+5.2f} 跌率{(sub['d5']<0).mean():>3.0%}"
              f"   D+10 {sub['d10'].mean():>+5.2f} 跌率{(sub['d10']<0).mean():>3.0%}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=float, default=3.0)
    ap.add_argument("--start", type=str, default=None)
    ap.add_argument("--end", type=str, default=None)
    args = ap.parse_args()
    all_dates = trading_dates()
    start = args.start or (pd.Timestamp(all_dates[-1]) - pd.Timedelta(days=int(args.years * 365))).strftime("%Y-%m-%d")
    end = args.end or all_dates[-1]
    dates = [d for d in all_dates if start <= d <= end]
    print(f"回测区间: {dates[0]} -> {dates[-1]}  ({len(dates)} 交易日)")
    print("候选:距MA50>=8 且 价<MA10 且 状态健康(高位回落)。负=卖对(避跌),跌率越高越该卖\n")

    recs = []
    for date in dates:
        for code, name in ETF_POOL:
            r = analyze_hist(code, name, as_of_date=date)
            st = r.get("状态")
            if st not in TP_ST:
                continue
            dist = _dist_value(r.get("距MA50", "0%"))
            price = float(r.get("现价", 0) or 0)
            ma10 = float(r.get("MA10", 0) or 0)
            if not (dist >= 8 and ma10 > 0 and price < ma10):
                continue
            below = days_below_ma10(code, date)
            fwds = [fwd(code, date, k) for k in (5, 10)]
            if below is None or any(v is None for v in fwds):
                continue
            recs.append({"dist": dist, "below": below, "d5": fwds[0], "d10": fwds[1]})

    df = pd.DataFrame(recs)
    n = len(df)
    print(f"高位回落候选点总数: {n}   基线 D+5 {df['d5'].mean():+.2f}(跌率{(df['d5']<0).mean():.0%})  "
          f"D+10 {df['d10'].mean():+.2f}(跌率{(df['d10']<0).mean():.0%})\n")
    if n == 0:
        return
    report(df, "dist", [(8, 10), (10, 15), (15, 20), (20, 99)],
           lambda l, h: f"距MA50 [{l},{h})")
    report(df, "below", [(1, 2), (2, 3), (3, 99)],
           lambda l, h: f"连续在MA10下 {l}日" + ("+" if h > 10 else ""))
    print("\n解读: 找 D+5/D+10 由正转负、跌率明显升高的门槛 → 那才是'真该止盈'的线。")


if __name__ == "__main__":
    main()
