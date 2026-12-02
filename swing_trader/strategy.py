"""右侧波段策略：只在趋势已经确认向上之后入场，用 ATR 和结构位管理止损。

入场 (收盘出信号，次日开盘执行)：
  趋势过滤: 收盘 > MA20 > MA60，MA20 向上，MACD 柱 > 0
  形态 A 放量突破: 收盘突破前 20 日最高价，量比 >= 1.5，收在当日振幅上部
  形态 B 回踩转强: 近 5 日回踩 MA20 附近，今日收盘站上昨日高点和 MA10
  防追高: 收盘离 MA20 不超过 3 个 ATR

出场：
  初始止损 / 保本止损 / 吊灯移动止损 (盘中触发)
  2R 部分止盈 (盘中触发)
  收盘跌破 MA10/MA20、时间止损、最长持有 (次日开盘执行)
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import Config
from .indicators import add_indicators


def generate_signals(df: pd.DataFrame, cfg: Config, market_ok: pd.Series | None = None) -> pd.DataFrame:
    """在行情数据上计算指标、入场信号、建议止损和信号评分。"""
    d = add_indicators(df, cfg)
    c, h, low = d["close"], d["high"], d["low"]

    trend = (
        (c > d["ma_mid"])
        & (d["ma_mid"] > d["ma_slow"])
        & (d["ma_mid"] > d["ma_mid"].shift(cfg.ma_slope_lookback))
        & (d["macd_hist"] > 0)
    )
    rng = (h - low).replace(0, np.nan)
    strong_close = ((c - low) / rng).fillna(1.0) >= cfg.strong_close_pct
    not_extended = (c - d["ma_mid"]) <= cfg.max_extension_atr * d["atr"]
    liquid = c >= cfg.min_price
    if cfg.min_avg_amount > 0:
        liquid &= d["avg_amount"] >= cfg.min_avg_amount

    breakout = (
        (c > d["prior_high"]) & (d["vol_ratio"] >= cfg.breakout_volume_ratio) & strong_close
    )
    touched = (low <= d[cfg.pullback_ma] * (1 + cfg.pullback_touch_pct)).astype(int)
    recent_touch = touched.rolling(cfg.pullback_window, min_periods=1).max().astype(bool)
    pullback = (
        recent_touch
        & (c > h.shift(1))
        & (c > d["ma_fast"])
        & (d["vol_ratio"] >= cfg.pullback_volume_ratio)
        & strong_close
    )

    base = trend & not_extended & liquid & d["atr"].notna()
    if market_ok is not None and cfg.use_market_filter:
        base &= market_ok.reindex(d.index).ffill().fillna(False).astype(bool)

    sig_a = base & breakout if cfg.enable_breakout else pd.Series(False, index=d.index)
    sig_b = base & pullback & ~sig_a if cfg.enable_pullback else pd.Series(False, index=d.index)

    d["signal"] = sig_a | sig_b
    d["setup"] = np.where(sig_a, "放量突破", np.where(sig_b, "回踩转强", ""))
    d["stop"] = initial_stop(d["close"], d["atr"], d["swing_low"], cfg)
    # 评分：相对强度 + 量能，用于信号多于仓位时排序
    d["score"] = d["ret_20"].fillna(0) * 100 + d["vol_ratio"].fillna(0).clip(upper=5)
    return d


def initial_stop(close, atr, swing_low, cfg: Config):
    """初始止损：ATR 止损和前低结构止损取更近（更高）者，但离收盘至少 min_stop_atr 个 ATR。"""
    atr_stop = close - cfg.stop_atr_mult * atr
    structure_stop = swing_low * 0.99
    stop = np.maximum(atr_stop, structure_stop)
    return np.minimum(stop, close - cfg.min_stop_atr * atr)


def market_filter(index_df: pd.DataFrame, cfg: Config) -> pd.Series:
    """大盘过滤：指数收盘在 market_ma 均线上方。"""
    c = index_df["close"]
    return c > c.rolling(cfg.market_ma, min_periods=cfg.market_ma).mean()


@dataclass
class StopState:
    entry_price: float
    init_stop: float
    stop: float
    highest_high: float
    highest_close: float
    partial_done: bool = False

    @property
    def risk_per_share(self) -> float:
        return max(self.entry_price - self.init_stop, 1e-9)

    def target_price(self, cfg: Config) -> float:
        return self.entry_price + cfg.take_profit_r * self.risk_per_share


def update_stop(state: StopState, bar: pd.Series, cfg: Config) -> float:
    """收盘后更新止损：保本 + 吊灯移动止损。止损只上移不下移。"""
    state.highest_high = max(state.highest_high, float(bar["high"]))
    state.highest_close = max(state.highest_close, float(bar["close"]))
    r = state.risk_per_share
    new_stop = state.stop
    if state.highest_close >= state.entry_price + cfg.breakeven_r * r or state.partial_done:
        new_stop = max(new_stop, state.entry_price * (1 + 0.002))
    if pd.notna(bar.get("atr")):
        new_stop = max(new_stop, state.highest_high - cfg.trail_atr_mult * float(bar["atr"]))
    state.stop = new_stop
    return new_stop


def close_exit_reason(state: StopState, bar: pd.Series, hold_days: int, cfg: Config) -> str | None:
    """收盘后检查是否需要次日开盘离场，返回原因或 None。"""
    if cfg.exit_ma != "none" and pd.notna(bar.get(cfg.exit_ma)) and bar["close"] < bar[cfg.exit_ma]:
        return f"收盘跌破{'MA' + str(cfg.ma_fast) if cfg.exit_ma == 'ma_fast' else 'MA' + str(cfg.ma_mid)}"
    if cfg.time_stop_days and hold_days >= cfg.time_stop_days:
        if state.highest_close < state.entry_price + cfg.time_stop_min_r * state.risk_per_share:
            return "时间止损"
    if cfg.max_hold_days and hold_days >= cfg.max_hold_days:
        return "达到最长持有天数"
    return None


def is_locked_limit(bar: pd.Series, cfg: Config, up: bool) -> bool:
    """一字涨停/跌停（全天无法成交）的近似判断。"""
    if cfg.price_limit <= 0 or pd.isna(bar.get("prev_close")):
        return False
    if bar["high"] != bar["low"]:
        return False
    chg = bar["close"] / bar["prev_close"] - 1
    return chg >= cfg.price_limit - 0.005 if up else chg <= -cfg.price_limit + 0.005
