"""仓位计算与交易成本。"""

from __future__ import annotations

import math

from .config import Config


def round_lot(shares: float, lot: int) -> int:
    return int(math.floor(shares / lot)) * lot if shares > 0 else 0


def position_size(equity: float, cash: float, entry: float, stop: float, cfg: Config) -> int:
    """固定风险仓位法：亏到止损时只损失 equity * risk_per_trade。"""
    risk_ps = entry - stop
    if risk_ps <= 0 or entry <= 0:
        return 0
    by_risk = equity * cfg.risk_per_trade / risk_ps
    by_cap = equity * cfg.max_position_pct / entry
    by_cash = cash / (entry * (1 + cfg.commission_rate)) - 1e-9
    return round_lot(min(by_risk, by_cap, by_cash), cfg.lot_size)


def commission(value: float, cfg: Config) -> float:
    return max(value * cfg.commission_rate, cfg.min_commission) if value > 0 else 0.0


def buy_cost(price: float, shares: int, cfg: Config) -> float:
    return commission(price * shares, cfg)


def sell_cost(price: float, shares: int, cfg: Config) -> float:
    value = price * shares
    return commission(value, cfg) + value * cfg.stamp_tax
