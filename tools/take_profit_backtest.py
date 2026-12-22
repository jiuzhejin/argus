#!/usr/bin/env python3
"""止盈判据回测检验(独立脚本，不改 scan.py)。

按 AGENTS.md 策略改动流程,先回测、零改动。忠实复现 check_holdings 止盈三档
(scan.py:1061-1077)，统计每档触发后的前瞻收益,评估"卖得对不对"。

止盈是卖出决策,衡量口径与加仓相反:
  触发后价格【下跌】(前瞻为负) = 卖对了(避开回撤)
  触发后价格【继续涨】(前瞻为正) = 卖早了(踏空)
理想止盈信号:触发后 D+k 前瞻收益应偏负(或至少接近0),说明兑现在相对高点。

三档(scan.py):
  hard : dist>=10 且 价<MA10 且 状态∈{多头/完好/接近支撑}
  soft : dist>=8  且 价<MA5 且 MA5拐头↓ 且 状态∈{跟随/多头/完好/接近支撑}
  watch: dist>=8  且 状态健康(仅提示保护,不卖)

用法:
    .venv/bin/python tools/take_profit_backtest.py [--years 2] [--start ..] [--end ..]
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
TP_SOFT_ST = ("◆ 趋势跟随", "□ 多头排列", "- 趋势完好", "▲ 接近支撑")
TP_HARD_ST = ("□ 多头排列", "- 趋势完好", "▲ 接近支撑")


def _cache(symbol):
    if symbol not in _CLOSE:
        df = pd.read_csv(get_cache_path(symbol)).sort_values("date").reset_index(drop=True)
        df["d"] = df["date"].astype(str).str[:10]
        _CLOSE[symbol] = df
    return _CLOSE[symbol]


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


def classify(r):
    """返回该点命中的最高止盈档: 'hard'/'soft'/'watch'/None。与 scan.py 同优先级。"""
    st = r.get("状态")
    dist = _dist_value(r.get("距MA50", "0%"))
    price = float(r.get("现价", 0) or 0)
    ma5 = float(r.get("MA5", 0) or 0)
    ma10 = float(r.get("MA10", 0) or 0)
    ma5dn = r.get("MA5拐头") == "↓"
    hard = dist >= 10 and ma10 > 0 and price < ma10 and st in TP_HARD_ST
    soft = dist >= 8 and ma5 > 0 and price < ma5 and ma5dn and st in TP_SOFT_ST
    watch = dist >= 8 and st in TP_SOFT_ST
    if hard:
        return "hard"
    if soft:
        return "soft"
    if watch:
        return "watch"
    return None


def summ(label, group):
    n = len(group)
    if n == 0:
        print(f"  {label:<18}{'0':>5}")
        return
    a = pd.DataFrame(group, columns=["d1", "d3", "d5", "d10"])
    # 卖出视角:后续下跌率 = 前瞻为负的比例(越高=止盈越及时)
    print(f"  {label:<16}{n:>5}  "
          f"D+1 {a['d1'].mean():>+5.2f}  D+3 {a['d3'].mean():>+5.2f}  "
          f"D+5 {a['d5'].mean():>+5.2f}  D+10 {a['d10'].mean():>+5.2f}   "
          f"[D+5跌率 {(a['d5']<0).mean():>3.0%}]")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=float, default=2.0)
    ap.add_argument("--start", type=str, default=None)
    ap.add_argument("--end", type=str, default=None)
    args = ap.parse_args()

    all_dates = trading_dates()
    start = args.start or (pd.Timestamp(all_dates[-1]) - pd.Timedelta(days=int(args.years * 365))).strftime("%Y-%m-%d")
    end = args.end or all_dates[-1]
    dates = [d for d in all_dates if start <= d <= end]
    print(f"回测区间: {dates[0]} -> {dates[-1]}  ({len(dates)} 交易日)")
    print("口径: 止盈=卖出,触发后前瞻【负=卖对(避跌)】【正=卖早(踏空)】; D+5跌率越高越及时\n")

    groups = {"hard": [], "soft": [], "watch": []}
    for date in dates:
        for code, name in ETF_POOL:
            r = analyze_hist(code, name, as_of_date=date)
            tag = classify(r)
            if tag is None:
                continue
            fwds = [fwd(code, date, k) for k in (1, 3, 5, 10)]
            if any(v is None for v in fwds):
                continue
            groups[tag].append(fwds)

    print("=== 止盈三档触发后前瞻表现 ===")
    summ("🟠 hard(跌破MA10)", groups["hard"])
    summ("🟠 soft(回落MA5下)", groups["soft"])
    summ("🟣 watch(利润保护)", groups["watch"])
    print("\n解读:")
    print("  hard/soft 是'建议卖/减',理想应后续偏跌(负值高/跌率高)才算兑现在高点;")
    print("  若触发后普遍继续涨(正值),说明止盈太早=踏空,判据可放宽。")


if __name__ == "__main__":
    main()
