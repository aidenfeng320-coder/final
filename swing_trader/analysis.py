"""交易计划分析：盈亏比计算 + 基于历史行情的胜率估算。

胜率估算方法（历史模拟）：
  把你输入的止损/止盈距离换算成 ATR 倍数（这样不同时期、不同波动的行情可以比较），
  然后在这只标的的历史上，从每个样本日的次日开盘「假装买入」，
  用同样 ATR 倍数的止损和止盈，最多持有 max_hold 根 K 线：
    - 先碰到止盈 → 盈利；先碰到止损 → 亏损（同一根 K 线两者都碰到，保守地算亏损）
    - 到期都没碰到 → 按收盘价离场
  样本有两种：系统发出买入信号的日子；以及全部交易日（作为对照）。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class PlanMetrics:
    entry: float
    stop: float
    target: float
    risk_per_share: float
    reward_per_share: float
    rr: float                  # 盈亏比 = 潜在盈利 / 潜在亏损
    breakeven_winrate: float   # 打平所需胜率 = 1 / (1 + 盈亏比)
    stop_pct: float
    target_pct: float
    shares: float
    risk_amount: float
    reward_amount: float
    position_value: float


def plan_metrics(entry: float, stop: float, target: float, equity: float,
                 risk_pct: float, lot: float = 1, max_position_pct: float = 1.0) -> PlanMetrics:
    if not stop < entry < target:
        raise ValueError("需要满足：止损价 < 买入价 < 止盈价")
    from .risk import round_lot
    risk_ps = entry - stop
    reward_ps = target - entry
    rr = reward_ps / risk_ps
    shares = min(equity * risk_pct / risk_ps, equity * max_position_pct / entry)
    shares = round_lot(shares, lot)
    return PlanMetrics(
        entry=entry, stop=stop, target=target, risk_per_share=risk_ps,
        reward_per_share=reward_ps, rr=rr, breakeven_winrate=1 / (1 + rr),
        stop_pct=risk_ps / entry, target_pct=reward_ps / entry, shares=shares,
        risk_amount=shares * risk_ps, reward_amount=shares * reward_ps,
        position_value=shares * entry,
    )


@dataclass
class WinRateResult:
    n: int
    win_rate: float            # 触及止盈的比例
    loss_rate: float
    timeout_rate: float
    avg_r: float               # 每笔平均盈亏（以 R 计，即期望值）
    avg_bars: float
    outcomes: pd.DataFrame     # 每个样本的结果
    profit_rate: float = 0.0   # 最终赚钱的比例（含到期离场时赚钱的），即通常说的「胜率」

    @property
    def ok(self) -> bool:
        return self.n > 0


def simulate_outcomes(df: pd.DataFrame, sample_mask: pd.Series, stop_atr: float, target_atr: float,
                      max_hold: int = 10, t_plus_one: bool = False, cost_r: float = 0.0
                      ) -> WinRateResult:
    """df 需要包含 open/high/low/close/atr。sample_mask 为 True 的日子收盘后决定买入，次日开盘成交。"""
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    low = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    a = df["atr"].to_numpy(float)
    idx = np.flatnonzero(sample_mask.reindex(df.index).fillna(False).to_numpy(bool))
    rows = []
    n_bars = len(df)
    for t in idx:
        e_i = t + 1
        if e_i >= n_bars or not np.isfinite(a[t]) or a[t] <= 0:
            continue
        entry = o[e_i]
        risk = stop_atr * a[t]
        stop, target = entry - risk, entry + target_atr * a[t]
        result, r, bars = None, 0.0, 0
        last_i = min(e_i + max_hold - 1, n_bars - 1)
        for j in range(e_i, last_i + 1):
            bars = j - e_i + 1
            if t_plus_one and j == e_i:
                continue
            hit_stop = low[j] <= stop
            hit_target = h[j] >= target
            if hit_stop:
                exit_px = min(o[j], stop) if j > e_i else stop  # 跳空低开按开盘价
                result, r = "止损", (exit_px - entry) / risk
                break
            if hit_target:
                exit_px = max(o[j], target) if j > e_i else target
                result, r = "止盈", (exit_px - entry) / risk
                break
        if result is None:
            if last_i - e_i + 1 < max_hold:
                continue  # 数据不足，丢弃该样本
            result, r = "到期", (c[last_i] - entry) / risk
        rows.append(dict(date=df.index[t], entry=entry, stop=stop, target=target,
                         result=result, r=r - cost_r, bars=bars))
    out = pd.DataFrame(rows)
    if out.empty:
        return WinRateResult(0, 0, 0, 0, 0, 0, out, 0)
    n = len(out)
    return WinRateResult(
        n=n,
        win_rate=(out["result"] == "止盈").mean(),
        loss_rate=(out["result"] == "止损").mean(),
        timeout_rate=(out["result"] == "到期").mean(),
        avg_r=out["r"].mean(),
        avg_bars=out["bars"].mean(),
        outcomes=out,
        profit_rate=(out["r"] > 0).mean(),
    )


def verdict(rr: float, est: WinRateResult | None, min_samples: int = 20) -> tuple[str, str]:
    """给出简单结论：(等级, 说明)。等级: good / ok / bad"""
    if rr < 1:
        return "bad", f"盈亏比 {rr:.2f} 小于 1：赚的比亏的少，除非胜率很高，否则不划算。"
    if est is None or est.n < min_samples:
        n = 0 if est is None else est.n
        tip = "盈亏比不错" if rr >= 2 else "盈亏比一般"
        return "ok", f"{tip}（{rr:.2f}），但历史样本只有 {n} 个，胜率估算不可靠，请谨慎。"
    edge = est.avg_r
    detail = (f"历史 {est.n} 个样本中：{est.profit_rate:.0%} 最终赚钱，{est.win_rate:.0%} 触及止盈，"
              f"{est.loss_rate:.0%} 触及止损，{est.timeout_rate:.0%} 到期离场。")
    if edge > 0.1:
        return "good", f"期望 +{edge:.2f}R/笔，这个止损止盈设置在历史上是赚钱的。" + detail
    if edge > 0:
        return "ok", f"期望只有 +{edge:.2f}R/笔，优势很薄，建议减小仓位。" + detail
    return "bad", f"期望 {edge:.2f}R/笔为负，历史上会亏钱，建议调整止损/止盈或放弃这笔交易。" + detail
