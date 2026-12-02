"""技术指标。所有指标只使用当前及以前的数据，不产生未来函数。"""

from __future__ import annotations

import pandas as pd

from .config import Config


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def atr(df: pd.DataFrame, n: int) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def macd_hist(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.Series:
    dif = ema(close, fast) - ema(close, slow)
    dea = ema(dif, signal)
    return 2 * (dif - dea)


def add_indicators(df: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    out = df.copy()
    c = out["close"]
    out["ma_fast"] = sma(c, cfg.ma_fast)
    out["ma_mid"] = sma(c, cfg.ma_mid)
    out["ma_slow"] = sma(c, cfg.ma_slow)
    out["atr"] = atr(out, cfg.atr_period)
    out["macd_hist"] = macd_hist(c)
    # 前 N 日最高价（不含当天），用于判断突破
    out["prior_high"] = out["high"].rolling(cfg.breakout_lookback).max().shift(1)
    out["swing_low"] = out["low"].rolling(cfg.swing_low_lookback).min()
    out["vol_ma"] = sma(out["volume"], cfg.volume_lookback).shift(1)
    out["vol_ratio"] = out["volume"] / out["vol_ma"]
    out["ret_20"] = c / c.shift(20) - 1
    if "amount" in out.columns:
        out["avg_amount"] = sma(out["amount"], cfg.volume_lookback)
    else:
        out["avg_amount"] = sma(c * out["volume"], cfg.volume_lookback)
    out["prev_close"] = c.shift(1)
    return out
