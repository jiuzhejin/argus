#!/usr/bin/env python3
"""另两个加仓分支的回测检验(独立脚本，不改 scan.py)。

按 AGENTS.md「策略改动流程」，先回测、零改动。检验 check_holdings 里另两个
会喊 🟢 加仓的分支的短期胜率，并试探"缩量回踩"类条件能否优化：

  分支1 ★低位确认      (scan.py:1157) —— 无条件加仓，仅分档
  分支2 □多头排列+入场  (scan.py:1197) —— 已有 dist<=3 + 量比0.85~1.9 + MA5↑ + 回踩 护栏
        (bull_entry_ok，见 scan.py:712)

对每个触发点统计 D+1~D+5 前瞻收益/胜率(用 ETF 缓存收盘价)，与基线对比。

用法:
    .venv/bin/python tools/add_branch_backtest.py [--years 2] [--start ..] [--end ..]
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


def _closes(symbol: str) -> pd.DataFrame:
    if symbol not in _CLOSE:
        df = pd.read_csv(get_cache_path(symbol)).sort_values("date").reset_index(drop=True)
        df["d"] = df["date"].astype(str).str[:10]
        _CLOSE[symbol] = df
    return _CLOSE[symbol]


def today_change(symbol: str, as_of: str) -> float | None:
    df = _closes(symbol)
    idx = df.index[df["d"] == as_of]
    if len(idx) == 0 or idx[0] == 0:
        return None
    i = idx[0]
    prev, cur = float(df["close"].iloc[i - 1]), float(df["close"].iloc[i])
    return (cur - prev) / prev * 100 if prev else None


def fwd_return(symbol: str, as_of: str, k: int) -> float | None:
    df = _closes(symbol)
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


def _summ(label, group):
    n = len(group)
    if n == 0:
        print(f"  {label:<26}{'0':>5}")
        return
    arr = pd.DataFrame(group, columns=[f"D+{k}" for k in range(1, 6)])
    m, w = arr.mean(), (arr > 0).mean()
    print(f"  {label:<24}{n:>5}"
          f"  D+3 {m['D+3']:>+6.2f}/{w['D+3']:>3.0%}"
          f"   D+5 {m['D+5']:>+6.2f}/{w['D+5']:>3.0%}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=float, default=2.0)
    ap.add_argument("--start", type=str, default=None)
    ap.add_argument("--end", type=str, default=None)
    args = ap.parse_args()

    all_dates = trading_dates()
    if args.start:
        start = args.start
    else:
        start = (pd.Timestamp(all_dates[-1]) - pd.Timedelta(days=int(args.years * 365))).strftime("%Y-%m-%d")
    end = args.end or all_dates[-1]
    dates = [d for d in all_dates if start <= d <= end]
    print(f"回测区间: {dates[0]} -> {dates[-1]}  ({len(dates)} 交易日)  [列: 样本 D+3 均值/胜率  D+5 均值/胜率]\n")

    low = []            # ★低位确认 全部
    low_shrink_pb = []  # ★低位确认 + 缩量 + 价<MA5
    bull = []           # ◇右侧试探(原□多头排列 + bull_entry_ok)
    bull_shrink = []    # 上 + 缩量
    for date in dates:
        for code, name in ETF_POOL:
            r = analyze_hist(code, name, as_of_date=date)
            st = r.get("状态")
            if st not in ("★ 低位确认", "□ 多头排列", "◇ 右侧试探"):
                continue
            price = float(r.get("现价", 0) or 0)
            ma5 = float(r.get("MA5", 0) or 0)
            vol = float(r.get("量比", 0) or 0)
            dist = _dist_value(r.get("距MA50", "0%"))
            ma5up = r.get("MA5拐头") == "↑"
            support = r.get("回踩MA50") == "是"
            fwds = [fwd_return(code, date, k) for k in range(1, 6)]
            if price <= 0 or ma5 <= 0 or any(v is None for v in fwds):
                continue
            shrink = 0 < vol < 1.0
            pullback = price < ma5

            if st == "★ 低位确认":
                low.append(fwds)
                if shrink and pullback:
                    low_shrink_pb.append(fwds)
            elif st in ("□ 多头排列", "◇ 右侧试探"):
                # 复现 scan.py:712 bull_entry_ok:多头排列(bull_align已满足) + dist<=3
                # + 0.85<=量比<=1.9 + MA5↑ + 回踩MA50
                entry_ok = st == "◇ 右侧试探" or (
                    dist <= 3.0 and 0.85 <= vol <= 1.9 and ma5up and support
                )
                if entry_ok:
                    bull.append(fwds)
                    if shrink:
                        bull_shrink.append(fwds)

    print("=== 分支1: ★ 低位确认 ===")
    _summ("全部(现判据:无条件加仓)", low)
    _summ("+缩量+价<MA5(试探)", low_shrink_pb)
    print("\n=== 分支2: ◇ 右侧试探(bull_entry_ok) ===")
    _summ("entry_ok(现判据)", bull)
    _summ("entry_ok+缩量(试探)", bull_shrink)
    print("\n注: 量比0.85~1.9 是 bull_entry_ok 现有护栏,'+缩量'指再叠加量比<1。")
    print("    对照同期 ▲接近支撑 加仓已改为'缩量+价<MA5'(近2年D+5约76%)。")


if __name__ == "__main__":
    main()
