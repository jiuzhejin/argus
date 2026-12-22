#!/usr/bin/env python3
"""完整持仓周期回测:对比4种出场规则(不改 scan.py)。

回答"弱化止盈、靠止损出场会不会把收益跌没":从买入信号进场,同一批交易用
不同出场规则跑到底,比最终到手收益、顶部回吐、最大回撤、胜率、持有天数。

进场(与 stoploss_backtest 同源): ★低位确认/◆趋势跟随/◇转强初期 首次触发。
出场规则:
  A 现状      : 高位止盈(hard:dist>=10&价<MA10 / soft:dist>=8&价<MA5&MA5↓) 或 止损(趋势偏弱确认破位)
  B 仅止损    : 只在止损(趋势偏弱确认破位,即跌破MA50)出场,不主动止盈  ← 你担心的方案
  C 跌破MA20  : 收盘跌破MA20 出场(折中,比MA10晚比MA50早) 或 止损
  D 移动止盈  : 从持仓最高收盘回撤>=X%出场(trailing) 或 止损; 测 X=8/10/12
口径:含C类赎回费(<7自然日1.5%)。回吐=持仓最高点浮盈 - 实际出场收益。

用法:
    .venv/bin/python tools/exit_rules_backtest.py [--years 3] [--start ..] [--end ..]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scan import ETF_POOL, _STATUS_RANK, get_cache_path  # noqa: E402
from backtest_strategy import analyze_hist, _dist_value  # noqa: E402

WEAK = "✗ 趋势偏弱"
BUY_SIG = ("★ 低位确认", "◆ 趋势跟随", "◇ 转强初期")
TP_SOFT_ST = ("◆ 趋势跟随", "□ 多头排列", "- 趋势完好", "▲ 接近支撑")
TP_HARD_ST = ("□ 多头排列", "- 趋势完好", "▲ 接近支撑")
REDEEM_FEE = 0.015
HOLD_FEE_DAYS = 7

_CHG: dict[str, dict] = {}


def chg_map(symbol):
    if symbol not in _CHG:
        df = pd.read_csv(get_cache_path(symbol)).sort_values("date")
        c = df["close"].astype(float).pct_change() * 100
        d = df["date"].astype(str).str[:10]
        _CHG[symbol] = {k: (round(v, 2) if pd.notna(v) else 0.0) for k, v in zip(d, c)}
    return _CHG[symbol]


def today_chg(symbol, date):
    return chg_map(symbol).get(date, 0.0)


def confirmed_breakdown(row, tchg):
    st = row.get("状态", "")
    dist = _dist_value(row.get("距MA50", "0%"))
    vol = float(row.get("量比", 0) or 0)
    return (st not in _STATUS_RANK or dist <= -3
            or (dist < 0 and vol >= 1.5 and tchg < 0))


def is_stop(row, tchg):
    return row.get("状态") == WEAK and confirmed_breakdown(row, tchg)


def is_takeprofit(row):
    st = row.get("状态", "")
    dist = _dist_value(row.get("距MA50", "0%"))
    price = float(row.get("现价", 0) or 0)
    ma5 = float(row.get("MA5", 0) or 0)
    ma10 = float(row.get("MA10", 0) or 0)
    hard = dist >= 10 and ma10 > 0 and price < ma10 and st in TP_HARD_ST
    soft = dist >= 8 and ma5 > 0 and price < ma5 and row.get("MA5拐头") == "↓" and st in TP_SOFT_ST
    return hard or soft


def make_exit(rule, trail=0.10):
    def exit_fn(row, pos, tchg):
        price = float(row.get("现价", 0) or 0)
        ma20 = float(row.get("MA20", 0) or 0)
        if rule == "A":
            if is_takeprofit(row):
                return "止盈"
            if is_stop(row, tchg):
                return "止损"
        elif rule == "B":
            if is_stop(row, tchg):
                return "止损"
        elif rule == "C":
            if ma20 > 0 and price < ma20:
                return "破MA20"
            if is_stop(row, tchg):
                return "止损"
        elif rule.startswith("D"):
            if pos["peak"] > 0 and price <= pos["peak"] * (1 - trail):
                return f"回撤{int(trail*100)}%"
            if is_stop(row, tchg):
                return "止损"
        return None
    return exit_fn


def run(history, dates, rule, trail=0.10):
    exit_fn = make_exit(rule, trail)
    trades = []
    open_pos = {}
    for date in dates:
        day = history[history["日期"] == date]
        rows = {r["代码"]: r for _, r in day.iterrows()}
        # 更新最高价 + 判出场
        for code in list(open_pos.keys()):
            row = rows.get(code)
            if row is None:
                continue
            pos = open_pos[code]
            price = float(row.get("现价", 0) or 0)
            if price > pos["peak"]:
                pos["peak"] = price
            tchg = today_chg(code, date)
            reason = exit_fn(row, pos, tchg)
            if reason:
                hold = (pd.Timestamp(date) - pd.Timestamp(pos["买入日期"])).days
                gross = price / pos["买入价"] - 1
                fee = REDEEM_FEE if hold < HOLD_FEE_DAYS else 0.0
                peak_ret = pos["peak"] / pos["买入价"] - 1
                trades.append({
                    "代码": code, "买入日": pos["买入日期"], "卖出日": date,
                    "持有天数": hold, "净收益": gross - fee, "毛收益": gross,
                    "峰值浮盈": peak_ret, "回吐": peak_ret - gross, "出场": reason,
                })
                del open_pos[code]
        # 开仓
        for _, row in day.iterrows():
            code = row["代码"]
            if row.get("状态") not in BUY_SIG or code in open_pos:
                continue
            prev = history[(history["代码"] == code) & (history["日期"] < date)].tail(1)
            if not prev.empty and prev.iloc[0]["状态"] == row.get("状态"):
                continue
            p = float(row.get("现价", 0) or 0)
            if p <= 0:
                continue
            open_pos[code] = {"买入日期": date, "买入价": p, "peak": p}
    # 期末盯市平掉
    last = dates[-1]
    lastrows = history[history["日期"] == last].set_index("代码")
    for code, pos in open_pos.items():
        if code not in lastrows.index:
            continue
        price = float(lastrows.loc[code].get("现价", 0) or 0)
        hold = (pd.Timestamp(last) - pd.Timestamp(pos["买入日期"])).days
        gross = price / pos["买入价"] - 1
        peak_ret = max(pos["peak"], price) / pos["买入价"] - 1
        trades.append({
            "代码": code, "买入日": pos["买入日期"], "卖出日": last, "持有天数": hold,
            "净收益": gross, "毛收益": gross, "峰值浮盈": peak_ret,
            "回吐": peak_ret - gross, "出场": "盯市",
        })
    return pd.DataFrame(trades)


def summ(rule, tr):
    if tr.empty:
        print(f"  {rule:<12} 无交易")
        return
    n = len(tr)
    print(f"  {rule:<12}{n:>4}笔  净均收益{tr['净收益'].mean()*100:>+6.2f}%  "
          f"胜率{(tr['净收益']>0).mean():>4.0%}  持有{tr['持有天数'].mean():>5.1f}天  "
          f"峰值浮盈{tr['峰值浮盈'].mean()*100:>+6.2f}%  回吐{tr['回吐'].mean()*100:>5.2f}%  "
          f"总净收益{tr['净收益'].sum()*100:>+7.1f}%")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=float, default=3.0)
    ap.add_argument("--start", type=str, default=None)
    ap.add_argument("--end", type=str, default=None)
    args = ap.parse_args()
    all_dates = pd.read_csv(get_cache_path("588000"))["date"].astype(str).str[:10]
    all_dates = sorted(all_dates.unique().tolist())
    start = args.start or (pd.Timestamp(all_dates[-1]) - pd.Timedelta(days=int(args.years*365))).strftime("%Y-%m-%d")
    end = args.end or all_dates[-1]
    dates = [d for d in all_dates if start <= d <= end]
    print(f"回测区间: {dates[0]} -> {dates[-1]}  ({len(dates)} 交易日)")
    print("含C类赎回费(<7天1.5%); 回吐=持仓最高浮盈-实际出场收益(越小越锁得住利润)\n")

    print("计算历史信号 ...")
    rows = []
    for date in dates:
        for code, name in ETF_POOL:
            r = analyze_hist(code, name, as_of_date=date)
            r["日期"] = date
            rows.append(r)
    history = pd.DataFrame(rows).sort_values(["日期", "代码"]).reset_index(drop=True)

    print("\n=== 出场规则对比 ===")
    summ("A 现状(止盈+止损)", run(history, dates, "A"))
    summ("B 仅止损MA50", run(history, dates, "B"))
    summ("C 跌破MA20", run(history, dates, "C"))
    for x in (0.08, 0.10, 0.12):
        summ(f"D 移动止盈{int(x*100)}%", run(history, dates, "D", trail=x))
    print("\n解读: 比总净收益(最终到手)+回吐(利润保护)+胜率。B若总收益不低于A且回吐可忍,")
    print("      说明'弱化止盈靠止损'不会把收益跌没; C/D 若更优则是更好的折中出场。")


if __name__ == "__main__":
    main()
