#!/usr/bin/env python3
"""加仓信号"坏桶过滤"候选的样本外3段验证(探索,不改 scan.py)。

近2年画像发现 ★低位确认 / □多头排列 的潜在坏点:
  F1 距MA100 >= 8%  (离长期均线太远=追高)  —— 两信号共验
  F2 当日涨跌 < -1%  (加仓当天大跌=趋势转坏征兆)
  F3 MA50斜率 > 1%   (趋势过陡=追高, 主要针对多头排列)

本脚本对每个信号×每个过滤条件,在3段独立窗口里对比:
  BAD  = 落入坏桶的点(拟被过滤掉)
  KEEP = 不在坏桶的点(拟保留加仓)
若 BAD 组三段都明显差于 KEEP 组 → 该过滤稳健有效,值得落地。

用法:
    .venv/bin/python tools/add_filter_oos.py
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


def _cache(symbol: str) -> pd.DataFrame:
    if symbol not in _CLOSE:
        df = pd.read_csv(get_cache_path(symbol)).sort_values("date").reset_index(drop=True)
        df["d"] = df["date"].astype(str).str[:10]
        _CLOSE[symbol] = df
    return _CLOSE[symbol]


def today_change(symbol, as_of):
    df = _cache(symbol)
    idx = df.index[df["d"] == as_of]
    if len(idx) == 0 or idx[0] == 0:
        return None
    i = idx[0]
    prev, cur = float(df["close"].iloc[i - 1]), float(df["close"].iloc[i])
    return (cur - prev) / prev * 100 if prev else None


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


def fwd5(symbol, as_of):
    df = _cache(symbol)
    idx = df.index[df["d"] == as_of]
    if len(idx) == 0:
        return None
    i = idx[0]
    if i + 5 >= len(df):
        return None
    base, fut = float(df["close"].iloc[i]), float(df["close"].iloc[i + 5])
    return (fut / base - 1) * 100 if base else None


def trading_dates():
    df = pd.read_csv(get_cache_path("588000"))
    return sorted(df["date"].astype(str).str[:10].unique().tolist())


def collect(start, end):
    dts = [d for d in trading_dates() if start <= d <= end]
    recs = {"★ 低位确认": [], "□ 多头排列": []}
    for date in dts:
        for code, name in ETF_POOL:
            r = analyze_hist(code, name, as_of_date=date)
            st = r.get("状态")
            if st not in recs:
                continue
            price = float(r.get("现价", 0) or 0)
            ma100 = float(r.get("MA100", 0) or 0)
            chg = today_change(code, date)
            slope = ma50_slope(code, date)
            d5 = fwd5(code, date)
            if price <= 0 or ma100 <= 0 or chg is None or slope is None or d5 is None:
                continue
            recs[st].append({
                "distMA100": (price / ma100 - 1) * 100,
                "chg": chg, "slope": slope, "d5": d5,
            })
    return {k: pd.DataFrame(v) for k, v in recs.items()}


FILTERS = {
    "F1 距MA100>=8%": lambda df: df["distMA100"] >= 8,
    "F2 当日<-1%": lambda df: df["chg"] < -1,
    "F3 MA50斜率>1%": lambda df: df["slope"] > 1,
}

WINDOWS = [
    ("2025-07-24", "2026-07-23", "近1年"),
    ("2024-07-24", "2025-07-23", "更早1年"),
    ("2023-07-24", "2024-07-23", "再早1年"),
]


def d5stat(sub):
    if len(sub) == 0:
        return "  n=0"
    return f"n={len(sub):<4} D+5均值{sub['d5'].mean():>+6.2f}% 胜率{(sub['d5']>0).mean():>3.0%}"


def main():
    data = {lab: collect(s, e) for s, e, lab in WINDOWS}
    for st in ("★ 低位确认", "□ 多头排列"):
        print("\n" + "#" * 66)
        print(f"# {st}")
        print("#" * 66)
        for fname, fn in FILTERS.items():
            print(f"\n[{fname}]  BAD=落入坏桶(拟过滤)  KEEP=保留加仓")
            for _, _, lab in WINDOWS:
                df = data[lab][st]
                if len(df) == 0:
                    print(f"  {lab:<7} (无样本)")
                    continue
                mask = fn(df)
                bad, keep = df[mask], df[~mask]
                print(f"  {lab:<7} BAD [{d5stat(bad)}]   KEEP [{d5stat(keep)}]")
    print("\n解读: 若某过滤的 BAD 组三段都明显差于 KEEP(收益更低/胜率更低),")
    print("      说明该坏桶稳健,过滤掉它可提升加仓质量; 否则不改。")


if __name__ == "__main__":
    main()
