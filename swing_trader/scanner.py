"""每日选股扫描 & 持仓管理：收盘后运行，给出明日操作计划。"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .config import Config
from .risk import drawdown_risk_mult, position_size
from .strategy import (StopState, close_exit_reason, generate_signals, market_filter,
                       update_stop)


def px(x: float) -> float:
    """价格显示精度：高价保留 2 位，低价币保留 6 位有效数字。"""
    if pd.isna(x):
        return x
    ax = abs(x)
    if ax >= 100:
        return round(x, 2)
    if ax >= 1:
        return round(x, 3)
    return float(f"{x:.6g}")


def scan(data: dict[str, pd.DataFrame], cfg: Config, equity: float, cash: float | None = None,
         index_df: pd.DataFrame | None = None, peak_equity: float | None = None) -> pd.DataFrame:
    """扫描最新交易日的入场信号，并给出止损、仓位、目标价。
    peak_equity 为账户历史最高权益，用于回撤熔断（不填则不启用）。"""
    cash = equity if cash is None else cash
    risk_mult = drawdown_risk_mult(equity, peak_equity, cfg) if peak_equity else 1.0
    mkt = market_filter(index_df, cfg) if index_df is not None else None
    rows = []
    for sym, df in data.items():
        d = generate_signals(df, cfg, mkt)
        if d.empty:
            continue
        last = d.iloc[-1]
        if not bool(last["signal"]):
            continue
        entry, stop = float(last["close"]), float(last["stop"])
        r = entry - stop
        shares = position_size(equity, cash, entry, stop, cfg, risk_mult)
        rows.append({
            "代码": sym, "日期": d.index[-1].date(), "形态": last["setup"], "收盘价": px(entry),
            "止损价": px(stop), "止损幅度": f"{r / entry:.1%}",
            "建议数量": shares, "仓位金额": round(shares * entry, 0),
            "最大亏损": round(shares * r, 0),
            "放弃追高价": px(entry * (1 + cfg.max_entry_gap)),
            f"{cfg.take_profit_r:g}R止盈价": px(entry + cfg.take_profit_r * r),
            "量比": round(float(last["vol_ratio"]), 2), "评分": round(float(last["score"]), 2),
        })
    res = pd.DataFrame(rows)
    return res.sort_values("评分", ascending=False).reset_index(drop=True) if len(res) else res


def load_positions(path: str | Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def review_positions(positions: list[dict], data: dict[str, pd.DataFrame], cfg: Config) -> pd.DataFrame:
    """持仓体检。positions 每项: {symbol, entry_date, entry_price, shares, init_stop, partial_done?}
    根据买入以来的行情重算移动止损，并检查是否触发离场条件。"""
    rows = []
    for p in positions:
        sym = str(p["symbol"])
        if sym not in data:
            rows.append({"代码": sym, "操作建议": "缺少行情数据"})
            continue
        d = generate_signals(data[sym], cfg)
        since = d[d.index >= pd.Timestamp(p["entry_date"])]
        if since.empty:
            rows.append({"代码": sym, "操作建议": "买入日之后没有行情"})
            continue
        entry = float(p["entry_price"])
        init_stop = float(p.get("init_stop") or d.loc[:p["entry_date"]].iloc[-1]["stop"])
        st = StopState(entry_price=entry, init_stop=init_stop, stop=init_stop,
                       highest_high=entry, highest_close=entry,
                       partial_done=bool(p.get("partial_done", False)))
        advice = "继续持有"
        for i, (_, bar) in enumerate(since.iterrows(), start=1):
            if i > 1 and bar["low"] <= st.stop:
                advice = f"已触发止损 {px(st.stop)}，应已离场"
                break
            update_stop(st, bar, cfg)
            reason = close_exit_reason(st, bar, i, cfg)
            if reason and i == len(since):
                advice = f"明日开盘卖出（{reason}）"
        last = since.iloc[-1]
        close = float(last["close"])
        r = st.risk_per_share
        if advice == "继续持有" and not st.partial_done and st.highest_high >= st.target_price(cfg):
            advice = f"已到 {cfg.take_profit_r:g}R，可止盈 {cfg.take_profit_pct:.0%}"
        rows.append({
            "代码": sym, "买入价": entry, "最新价": px(close),
            "浮盈R": round((close - entry) / r, 2), "浮盈%": f"{close / entry - 1:.1%}",
            "当前止损": px(st.stop), "持有K线数": len(since),
            f"{cfg.take_profit_r:g}R目标": px(st.target_price(cfg)), "操作建议": advice,
        })
    return pd.DataFrame(rows)
