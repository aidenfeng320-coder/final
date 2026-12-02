"""组合级回测引擎（日线）。

执行顺序（每个交易日）：
  1. 开盘：执行昨日收盘产生的离场指令
  2. 开盘：按评分执行昨日收盘产生的买入信号（高开过多/一字涨停放弃；回撤熔断时减仓或暂停）
  3. 盘中：已持仓（非当日买入，T+1）检查止损、2R 部分止盈
  4. 收盘：更新移动止损，检查收盘离场条件，生成新信号，记录权益
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .config import Config
from .metrics import performance
from .risk import buy_cost, drawdown_risk_mult, position_size, round_lot, sell_cost
from .strategy import (StopState, close_exit_reason, generate_signals, is_locked_limit,
                       market_filter, update_stop)


@dataclass
class Position:
    symbol: str
    setup: str
    entry_date: pd.Timestamp
    shares: float
    initial_shares: float
    state: StopState
    cost: float                      # 买入金额 + 手续费
    proceeds: float = 0.0            # 已卖出所得（扣费）
    sold_value: float = 0.0          # 已卖出成交额（用于计算平均卖价）
    hold_days: int = 0
    pending_exit: str | None = None


@dataclass
class BacktestResult:
    equity: pd.Series
    trades: pd.DataFrame
    stats: dict
    signals: dict[str, pd.DataFrame] = field(repr=False, default_factory=dict)


class Backtester:
    def __init__(self, data: dict[str, pd.DataFrame], cfg: Config,
                 index_df: pd.DataFrame | None = None):
        self.cfg = cfg
        mkt = market_filter(index_df, cfg) if index_df is not None else None
        self.data = {s: generate_signals(df, cfg, mkt) for s, df in data.items() if len(df)}

    # ------------------------------------------------------------------
    def run(self, start=None, end=None) -> BacktestResult:
        cfg = self.cfg
        dates = sorted(set().union(*[df.index for df in self.data.values()])) if self.data else []
        dates = [d for d in dates if (start is None or d >= pd.Timestamp(start))
                 and (end is None or d <= pd.Timestamp(end))]
        cash = cfg.initial_capital
        equity_prev = cash
        positions: dict[str, Position] = {}
        pending_entries: list[dict] = []
        trades: list[dict] = []
        equity_curve: dict = {}
        last_close: dict[str, float] = {}
        peak = cash                 # 回撤熔断用的权益高点
        halt_left = 0               # 暂停开仓剩余 K 线数
        self.halt_events: list = []

        def sell(pos: Position, price: float, shares: float, date, reason: str):
            nonlocal cash
            px = price * (1 - cfg.slippage)
            net = px * shares - sell_cost(px, shares, cfg)
            cash += net
            pos.proceeds += net
            pos.sold_value += px * shares
            pos.shares -= shares
            if pos.shares <= 1e-12:
                pnl = pos.proceeds - pos.cost
                init_risk = pos.state.risk_per_share * pos.initial_shares
                trades.append(dict(
                    symbol=pos.symbol, setup=pos.setup, entry_date=pos.entry_date.date(),
                    exit_date=pd.Timestamp(date).date(), entry_price=round(pos.state.entry_price, 3),
                    exit_price=round(pos.sold_value / pos.initial_shares, 3),
                    shares=pos.initial_shares, pnl=round(pnl, 2),
                    return_pct=pnl / pos.cost, r_multiple=pnl / init_risk if init_risk else 0.0,
                    hold_days=pos.hold_days, exit_reason=reason))
                del positions[pos.symbol]

        for date in dates:
            bars = {s: df.loc[date] for s, df in self.data.items() if date in df.index}

            # 1. 开盘执行离场指令
            for sym in list(positions):
                pos = positions[sym]
                bar = bars.get(sym)
                if pos.pending_exit and bar is not None and not is_locked_limit(bar, cfg, up=False):
                    sell(pos, float(bar["open"]), pos.shares, date, pos.pending_exit)

            # 2. 开盘执行买入（回撤熔断：减仓或暂停）
            risk_mult = 0.0 if halt_left > 0 else drawdown_risk_mult(equity_prev, peak, cfg)
            if risk_mult == 0.0 and halt_left == 0:
                halt_left = max(cfg.dd_cooldown_bars, 1)
                self.halt_events.append(date)
            if risk_mult == 0.0:
                pending_entries = []
            for cand in sorted(pending_entries, key=lambda x: -x["score"]):
                sym = cand["symbol"]
                bar = bars.get(sym)
                if len(positions) >= cfg.max_positions or sym in positions or bar is None:
                    continue
                if is_locked_limit(bar, cfg, up=True):
                    continue
                open_px = float(bar["open"])
                if open_px > cand["signal_close"] * (1 + cfg.max_entry_gap) or open_px <= cand["stop"]:
                    continue
                px = open_px * (1 + cfg.slippage)
                shares = position_size(equity_prev, cash, px, cand["stop"], cfg, risk_mult)
                if shares < cfg.lot_size:
                    continue
                fee = buy_cost(px, shares, cfg)
                if px * shares + fee > cash:
                    continue
                cash -= px * shares + fee
                positions[sym] = Position(
                    symbol=sym, setup=cand["setup"], entry_date=date, shares=shares,
                    initial_shares=shares, cost=px * shares + fee,
                    state=StopState(entry_price=px, init_stop=cand["stop"], stop=cand["stop"],
                                    highest_high=px, highest_close=px))
            pending_entries = []

            # 3. 盘中止损 / 部分止盈
            for sym in list(positions):
                pos = positions[sym]
                bar = bars.get(sym)
                if bar is None or (cfg.t_plus_one and pos.entry_date == date):
                    continue
                if is_locked_limit(bar, cfg, up=False):
                    continue
                o, h, low = float(bar["open"]), float(bar["high"]), float(bar["low"])
                st = pos.state
                target = st.target_price(cfg)
                can_partial = (not st.partial_done and cfg.take_profit_pct > 0
                               and pos.shares >= 2 * cfg.lot_size)

                def take_partial(price):
                    qty = round_lot(pos.shares * cfg.take_profit_pct, cfg.lot_size)
                    if 0 < qty < pos.shares:
                        sell(pos, price, qty, date, "部分止盈")
                        st.partial_done = True

                if can_partial and o >= target:
                    take_partial(o)
                    can_partial = False
                if o <= st.stop:
                    sell(pos, o, pos.shares, date, "跳空止损")
                    continue
                if low <= st.stop:
                    sell(pos, st.stop, pos.shares, date, "止损/移动止损")
                    continue
                if can_partial and h >= target:
                    take_partial(target)

            # 4. 收盘：更新止损、离场检查、记录权益、生成信号
            for sym, pos in positions.items():
                bar = bars.get(sym)
                if bar is None:
                    continue
                pos.hold_days += 1
                update_stop(pos.state, bar, cfg)
                if pos.pending_exit is None:
                    reason = close_exit_reason(pos.state, bar, pos.hold_days, cfg)
                    if reason:
                        pos.pending_exit = reason

            for sym, bar in bars.items():
                last_close[sym] = float(bar["close"])
            equity = cash + sum(p.shares * last_close.get(s, p.state.entry_price)
                                for s, p in positions.items())
            equity_curve[date] = equity
            equity_prev = equity
            if halt_left > 0:
                halt_left -= 1
                if halt_left == 0:
                    peak = equity      # 冷静期结束，以当前权益作为新的起点
            peak = max(peak, equity)

            for sym, bar in bars.items():
                if bool(bar["signal"]) and sym not in positions:
                    pending_entries.append(dict(symbol=sym, setup=bar["setup"], score=float(bar["score"]),
                                                stop=float(bar["stop"]), signal_close=float(bar["close"])))

        # 回测结束，按最后收盘价平仓统计
        if dates:
            for sym in list(positions):
                pos = positions[sym]
                sell(pos, last_close[sym] / (1 - cfg.slippage), pos.shares, dates[-1], "回测结束平仓")

        eq = pd.Series(equity_curve, name="equity", dtype=float)
        tr = pd.DataFrame(trades)
        stats = performance(eq, tr, cfg.initial_capital, cfg.periods_per_year)
        return BacktestResult(equity=eq, trades=tr, stats=stats, signals=self.data)
