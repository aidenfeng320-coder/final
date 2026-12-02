"""仓位计算与交易成本。"""

from __future__ import annotations

import math

from .config import Config


def round_lot(shares: float, lot: float) -> float:
    """按最小交易单位向下取整。整数单位返回 int，小数单位（加密货币）返回 float。"""
    if shares <= 0:
        return 0
    n = math.floor(shares / lot + 1e-9)
    if float(lot).is_integer():
        return int(n * lot)
    decimals = max(0, -math.floor(math.log10(lot)))
    return round(n * lot, decimals)


def position_size(equity: float, cash: float, entry: float, stop: float, cfg: Config,
                  risk_mult: float = 1.0) -> float:
    """固定风险仓位法：亏到止损时只损失 equity * risk_per_trade * risk_mult。"""
    risk_ps = entry - stop
    if risk_ps <= 0 or entry <= 0 or risk_mult <= 0:
        return 0
    by_risk = equity * cfg.risk_per_trade * risk_mult / risk_ps
    by_cap = equity * cfg.max_position_pct / entry
    by_cash = cash / (entry * (1 + cfg.commission_rate)) - 1e-9
    return round_lot(min(by_risk, by_cap, by_cash), cfg.lot_size)


def commission(value: float, cfg: Config) -> float:
    return max(value * cfg.commission_rate, cfg.min_commission) if value > 0 else 0.0


def buy_cost(price: float, shares: float, cfg: Config) -> float:
    return commission(price * shares, cfg)


def sell_cost(price: float, shares: float, cfg: Config) -> float:
    value = price * shares
    return commission(value, cfg) + value * cfg.stamp_tax


def drawdown_risk_mult(equity: float, peak: float, cfg: Config) -> float:
    """回撤熔断：回撤超过 dd_halt_at 返回 0（停止开仓），超过 dd_reduce_at 返回打折系数。"""
    if peak <= 0:
        return 1.0
    dd = 1 - equity / peak
    if cfg.dd_halt_at and dd >= cfg.dd_halt_at:
        return 0.0
    if cfg.dd_reduce_at and dd >= cfg.dd_reduce_at:
        return cfg.dd_reduce_factor
    return 1.0
