#!/usr/bin/env python3
"""弱势修复早期试仓回测（独立脚本，不改 scan.py）。

验证问题：当前策略把「↗ 弱势修复」作为观察标签，是否因此系统性错过
反弹初段；以及这个标签作为小仓试探点时，后续收益和回撤是否可接受。

方法：复用 backtest_strategy.analyze_hist，逐交易日扫描当前 ETF 池；只取
「↗ 弱势修复」从其他状态首次切入的日期，统计 D+5/D+10/D+20 收益、
20 日最大有利/不利波动，并按多个独立时间窗拆分，避免只看近期反弹。

用法：
    .venv/bin/python tools/weak_repair_entry_backtest.py
    .venv/bin/python tools/weak_repair_entry_backtest.py --code 560780
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest_strategy import analyze_hist  # noqa: E402
from scan import ETF_POOL, get_cache_path  # noqa: E402

TARGET = "↗ 弱势修复"


def closes(code: str) -> pd.DataFrame:
    df = pd.read_csv(get_cache_path(code)).sort_values("date").reset_index(drop=True)
    df["d"] = df["date"].astype(str).str[:10]
    df["close"] = df["close"].astype(float)
    return df


def fwd(df: pd.DataFrame, i: int, days: int) -> float | None:
    if i + days >= len(df):
        return None
    return (df.loc[i + days, "close"] / df.loc[i, "close"] - 1) * 100


def excursion(df: pd.DataFrame, i: int, days: int) -> tuple[float | None, float | None]:
    end = min(len(df), i + days + 1)
    window = df.iloc[i:end]["close"]
    if window.empty or df.loc[i, "close"] == 0:
        return None, None
    base = df.loc[i, "close"]
    return (window.max() / base - 1) * 100, (window.min() / base - 1) * 100


def collect(code: str, name: str, dates: list[str]) -> pd.DataFrame:
    df = closes(code)
    rows = []
    previous = None
    for date in dates:
        match = df.index[df["d"] == date]
        if len(match) == 0:
            continue
        i = int(match[0])
        row = analyze_hist(code, name, as_of_date=date)
        status = row.get("状态", "")
        if status == TARGET and previous != TARGET:
            favorable, adverse = excursion(df, i, 20)
            rows.append({
                "代码": code,
                "名称": name,
                "日期": date,
                "价格": float(df.loc[i, "close"]),
                "D+5": fwd(df, i, 5),
                "D+10": fwd(df, i, 10),
                "D+20": fwd(df, i, 20),
                "20日最大上涨": favorable,
                "20日最大回撤": adverse,
            })
        previous = status
    return pd.DataFrame(rows)


def show(df: pd.DataFrame, label: str, details: bool = True) -> None:
    print(f"\n{label}: {len(df)} 个首次修复点")
    if df.empty:
        return
    for col in ["D+5", "D+10", "D+20", "20日最大上涨", "20日最大回撤"]:
        values = df[col].dropna()
        if values.empty:
            continue
        print(f"  {col}: 均值 {values.mean():+.2f}% | 中位数 {values.median():+.2f}% | 胜率 {(values > 0).mean():.0%}")
    if not details:
        return
    print("  触发明细:")
    print(df.to_string(index=False, formatters={
        "价格": "{:.3f}".format,
        "D+5": lambda v: "-" if pd.isna(v) else f"{v:+.2f}%",
        "D+10": lambda v: "-" if pd.isna(v) else f"{v:+.2f}%",
        "D+20": lambda v: "-" if pd.isna(v) else f"{v:+.2f}%",
        "20日最大上涨": lambda v: "-" if pd.isna(v) else f"{v:+.2f}%",
        "20日最大回撤": lambda v: "-" if pd.isna(v) else f"{v:+.2f}%",
    }))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default=None, help="只回测单只 ETF")
    args = ap.parse_args()

    anchor = closes("588000")
    dates = anchor["d"].tolist()
    end = pd.Timestamp(dates[-1])
    start = end - pd.Timedelta(days=730)
    dates = [d for d in dates if pd.Timestamp(d) >= start]
    print(f"回测区间: {dates[0]} -> {dates[-1]} ({len(dates)} 个交易日)")
    items = [(args.code, next((n for c, n in ETF_POOL if c == args.code), args.code))] if args.code else ETF_POOL

    all_rows = []
    for code, name in items:
        try:
            got = collect(code, name, dates)
        except FileNotFoundError:
            print(f"跳过 {code}: 缺少历史缓存")
            continue
        if not got.empty:
            all_rows.append(got)
            if args.code:
                show(got, f"{code} {name}")

    if not all_rows:
        print("没有找到弱势修复触发点")
        return
    all_df = pd.concat(all_rows, ignore_index=True)
    if not args.code:
        show(all_df, "全 ETF 池汇总", details=False)
        for label, lo, hi in [
            ("前 1/3 窗口", dates[0], dates[len(dates) // 3 - 1]),
            ("中 1/3 窗口", dates[len(dates) // 3], dates[2 * len(dates) // 3 - 1]),
            ("后 1/3 窗口", dates[2 * len(dates) // 3], dates[-1]),
        ]:
            show(all_df[(all_df["日期"] >= lo) & (all_df["日期"] <= hi)], f"{label} {lo}..{hi}", details=False)


if __name__ == "__main__":
    main()
