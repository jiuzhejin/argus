#!/usr/bin/env python3
"""止盈 × MA50斜率 分组验证(探索,不改 scan.py)。

假设:止盈判据(hard/soft)误杀发生在上升趋势里(高位回踩只是洗盘),
在走弱趋势里止盈才对。用 MA50 斜率作趋势代理,分两组看触发后前瞻:
  斜率>0 (趋势向上): 若止盈后仍涨(前瞻正) → 不该卖(踏空)
  斜率<=0(趋势走平/下): 若止盈后下跌(前瞻负) → 该卖(避跌)
若5段样本外都呈现"向上组踏空、向下组避跌",则收紧方向明确:
  趋势向上时不止盈(或降级观察),趋势走弱时才止盈。

用法:
    .venv/bin/python tools/take_profit_slope_oos.py
"""
from __future__ import annotations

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

WINDOWS = [
    ("2025-07-24", "2026-07-23", "2025-26"),
    ("2024-07-24", "2025-07-23", "2024-25"),
    ("2023-07-24", "2024-07-23", "2023-24"),
    ("2022-07-24", "2023-07-23", "2022-23"),
    ("2021-07-24", "2022-07-23", "2021-22"),
]


def _cache(symbol):
    if symbol not in _CLOSE:
        df = pd.read_csv(get_cache_path(symbol)).sort_values("date").reset_index(drop=True)
        df["d"] = df["date"].astype(str).str[:10]
        _CLOSE[symbol] = df
    return _CLOSE[symbol]


def ma50_slope(symbol, as_of):
    df = _cache(symbol)
    idx = df.index[df["d"] == as_of]
    if len(idx) == 0:
        return None
    i = idx[0]
    if i < 60:
        return None
    ma50 = df["close"].astype(float).rolling(50).mean()
    now, past = ma50.iloc[i], ma50.iloc[i - 10]
    return (now - past) / past * 100 if past else None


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
    st = r.get("状态")
    dist = _dist_value(r.get("距MA50", "0%"))
    price = float(r.get("现价", 0) or 0)
    ma5 = float(r.get("MA5", 0) or 0)
    ma10 = float(r.get("MA10", 0) or 0)
    ma5dn = r.get("MA5拐头") == "↓"
    if dist >= 10 and ma10 > 0 and price < ma10 and st in TP_HARD_ST:
        return "hard"
    if dist >= 8 and ma5 > 0 and price < ma5 and ma5dn and st in TP_SOFT_ST:
        return "soft"
    return None


def stat(g):
    if not g:
        return "n=0"
    a = pd.DataFrame(g, columns=["d5", "d10"])
    return (f"n={len(a):<4} D+5 {a['d5'].mean():>+5.2f} D+10 {a['d10'].mean():>+5.2f} "
            f"跌率{(a['d5']<0).mean():>3.0%}")


def main():
    print("止盈(hard+soft合并) × MA50斜率 分组; 口径:向上组应'踏空(正)',向下组应'避跌(负)'\n")
    for s, e, lab in WINDOWS:
        dates = [d for d in trading_dates() if s <= d <= e]
        up, flat_dn = [], []
        for date in dates:
            for code, name in ETF_POOL:
                r = analyze_hist(code, name, as_of_date=date)
                if classify(r) is None:
                    continue
                slope = ma50_slope(code, date)
                fwds = [fwd(code, date, k) for k in (5, 10)]
                if slope is None or any(v is None for v in fwds):
                    continue
                (up if slope > 0 else flat_dn).append(fwds)
        print(f"{lab}:")
        print(f"   趋势向上(MA50斜率>0)  {stat(up)}")
        print(f"   趋势走平/下(<=0)      {stat(flat_dn)}")
    print("\n解读: 若各段【向上组后续偏涨(不该卖)】且【向下组后续偏跌(该卖)】方向一致,")
    print("      则止盈应加'趋势向上不止盈'过滤——直接解决上涨中被误止盈(如医药)。")


if __name__ == "__main__":
    main()
