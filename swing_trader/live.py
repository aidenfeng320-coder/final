"""盘中实时监控：用最新价格合成「今天的日 K 线」，实时判断买入信号，并反推触发价。

说明：
  系统规则基于日线收盘。盘中的判断是「假如今天就以现价收盘」的预判，收盘前可能变化。
  成交量优先取日线中当天的实时累计量，并按已交易时间比例折算成全天量（开盘后不久误差较大）。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import Config
from .risk import position_size
from .strategy import generate_signals

SESSION_BARS_5M = {"us": 78, "ca": 78, "crypto": 288, "cn": 48}
HISTORY_BARS = 260  # 计算指标所需的历史长度（MA60 + 指数平滑预热）


# ---------------------------------------------------------------- 数据
def fetch_intraday(symbols: list[str], interval: str = "5m") -> dict[str, pd.DataFrame]:
    """批量获取最近几天的盘中 K 线（yfinance）。返回 {代码: DataFrame(open,high,low,close,volume)}。"""
    import yfinance as yf
    if not symbols:
        return {}
    raw = yf.download(symbols, period="5d", interval=interval, group_by="ticker",
                      progress=False, prepost=False, auto_adjust=True, threads=True)
    out = {}
    for s in symbols:
        try:
            df = raw[s] if isinstance(raw.columns, pd.MultiIndex) else raw
        except KeyError:
            continue
        df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(
            subset=["close"])
        if len(df):
            out[s] = df
    return out


def fetch_daily(symbols: list[str], period: str = "2y") -> dict[str, pd.DataFrame]:
    """批量获取日线（复权）。"""
    import yfinance as yf
    from .data import normalize
    raw = yf.download(symbols, period=period, interval="1d", group_by="ticker",
                      progress=False, auto_adjust=True, threads=True)
    out = {}
    for s in symbols:
        try:
            df = raw[s] if isinstance(raw.columns, pd.MultiIndex) else raw
            df = df.dropna(subset=["Close"])
            if len(df):
                out[s] = normalize(df.reset_index().rename(columns={"Date": "date"}))
        except (KeyError, ValueError):
            continue
    return out


def session_bar(intraday: pd.DataFrame) -> tuple[pd.Timestamp, dict, int]:
    """把最近一个交易日的盘中 K 线合成一根日 K 线。返回 (日期, bar, 已有的5分钟K线数)。"""
    idx = intraday.index
    local = idx.tz_localize(None) if idx.tz is not None else idx
    day = local.normalize()
    last_day = day[-1]
    today = intraday[day == last_day]
    bar = dict(open=float(today["open"].iloc[0]), high=float(today["high"].max()),
               low=float(today["low"].min()), close=float(today["close"].iloc[-1]),
               volume=float(today["volume"].sum()))
    return pd.Timestamp(last_day), bar, len(today)


def merge_live(daily: pd.DataFrame, day: pd.Timestamp, bar: dict, volume_scale: float = 1.0
               ) -> pd.DataFrame:
    """用盘中合成的 K 线替换/追加日线中当天的那一根。volume_scale 用于把已成交量折算为全天量。"""
    df = daily[daily.index < day].copy()
    row = dict(bar)
    row["volume"] = bar["volume"] * volume_scale
    if "amount" in df.columns:
        row["amount"] = row["close"] * row["volume"]
    df.loc[day, list(row)] = list(row.values())
    return df.sort_index()


# ---------------------------------------------------------------- 触发价
def _signal_if_close(base: pd.DataFrame, price: float, cfg: Config, market_ok) -> tuple[bool, pd.Series]:
    """假设最后一根 K 线以 price 收盘（最高/最低随之扩展），返回是否出信号及该行。"""
    df = base.copy()
    i = df.index[-1]
    df.loc[i, "close"] = price
    df.loc[i, "high"] = max(df.loc[i, "high"], price)
    df.loc[i, "low"] = min(df.loc[i, "low"], price)
    d = generate_signals(df, cfg, market_ok)
    return bool(d["signal"].iloc[-1]), d.iloc[-1]


def trigger_range(base: pd.DataFrame, cfg: Config, market_ok=None, lo_pct: float = 0.10,
                  hi_pct: float = 0.15, grid: int = 26) -> tuple[float | None, float | None]:
    """在现价附近搜索：收盘价落在什么区间会出买入信号。返回 (最低触发价, 最高可买价)，无则 None。"""
    base = base.iloc[-HISTORY_BARS:]
    cur = float(base["close"].iloc[-1])
    prices = np.linspace(cur * (1 - lo_pct), cur * (1 + hi_pct), grid)
    flags = [_signal_if_close(base, p, cfg, market_ok)[0] for p in prices]
    if not any(flags):
        return None, None
    first = flags.index(True)
    last = len(flags) - 1 - flags[::-1].index(True)

    def boundary(true_p: float, false_p: float) -> float:
        """二分逼近信号成立/不成立的分界，返回成立一侧的价格。"""
        for _ in range(7):
            mid = (true_p + false_p) / 2
            if _signal_if_close(base, mid, cfg, market_ok)[0]:
                true_p = mid
            else:
                false_p = mid
        return true_p

    low_trig = prices[first] if first == 0 else boundary(prices[first], prices[first - 1])
    high_trig = prices[last] if last == len(prices) - 1 else boundary(prices[last], prices[last + 1])
    return float(low_trig), float(high_trig)


@dataclass
class LiveStatus:
    symbol: str
    time: pd.Timestamp | None
    price: float
    change: float
    status: str            # 已触发 / 接近 / 等待 / 等待放量 / 等待回踩 / 涨过头 / 趋势不符 / 数据不足
    trigger: float | None  # 收盘需站上的价格
    upper: float | None    # 超过此价视为追高，不再出信号
    distance: float | None # 现价距触发价
    stop: float | None
    target: float | None
    shares: float
    vol_ratio: float | None
    trend_ok: bool
    setup: str


def evaluate(symbol: str, daily: pd.DataFrame, intraday: pd.DataFrame | None, cfg: Config,
             equity: float, market_ok: pd.Series | None = None, market: str = "us",
             near_pct: float = 0.02) -> LiveStatus:
    """对一只标的做实时评估。"""
    when = None
    df = daily
    if intraday is not None and len(intraday):
        day, bar, n_bars = session_bar(intraday)
        if day in daily.index and daily.loc[day, "volume"] > 0:
            # 盘中 5 分钟成交量不可靠（常与日线对不上），优先用日线里当天的实时累计量
            bar["volume"] = float(daily.loc[day, "volume"])
        full = SESSION_BARS_5M.get(market, 78)
        scale = full / max(n_bars, full * 0.1) if n_bars < full else 1.0
        df = merge_live(daily, day, bar, scale)
        when = intraday.index[-1]
    if len(df) < cfg.ma_slow + 30:
        return LiveStatus(symbol, when, float(df["close"].iloc[-1]) if len(df) else np.nan, 0, "数据不足",
                          None, None, None, None, None, 0, None, False, "")

    base = df.iloc[-HISTORY_BARS:]
    price = float(base["close"].iloc[-1])
    prev = float(base["close"].iloc[-2])
    ok_now, row = _signal_if_close(base, price, cfg, market_ok)
    trend_ok = bool(row["ma_mid"] > row["ma_slow"])
    low_t, high_t = trigger_range(base, cfg, market_ok)
    need_volume = False
    if not ok_now and low_t is None and trend_ok and cfg.enable_pullback:
        # 回踩已出现但量能不够时：假设量能达标，再算一次触发价
        vr = row["vol_ratio"]
        if pd.notna(vr) and vr < cfg.pullback_volume_ratio and vr > 0:
            boosted = base.copy()
            boosted.iloc[-1, boosted.columns.get_loc("volume")] *= cfg.pullback_volume_ratio / vr * 1.01
            low_t, high_t = trigger_range(boosted, cfg, market_ok)
            need_volume = low_t is not None

    stop = target = None
    shares = 0.0
    if ok_now:
        status, ref = "已触发", price
    elif need_volume:
        status, ref = "等待放量", max(low_t, price)
    elif low_t is not None and low_t > price:
        status = "接近" if (low_t / price - 1) <= near_pct else "等待"
        ref = low_t
    elif low_t is not None and high_t is not None and price > high_t:
        status, ref = "涨过头", None
    else:
        status, ref = ("趋势不符" if not trend_ok else "等待回踩"), None
    if ref is not None:
        _, r = _signal_if_close(base, ref, cfg, market_ok)  # 止损只与价格有关，与量能无关
        stop = float(r["stop"])
        if stop < ref:
            target = ref + cfg.take_profit_r * (ref - stop)
            shares = position_size(equity, equity, ref, stop, cfg)
    setup = str(row["setup"]) if ok_now else ""
    return LiveStatus(
        symbol=symbol, time=when, price=price, change=price / prev - 1, status=status,
        trigger=low_t, upper=high_t,
        distance=(low_t / price - 1) if low_t is not None else None,
        stop=stop, target=target, shares=shares,
        vol_ratio=float(row["vol_ratio"]) if pd.notna(row["vol_ratio"]) else None,
        trend_ok=trend_ok, setup=setup,
    )


def live_market_ok(index_daily: pd.DataFrame | None, index_intraday: pd.DataFrame | None,
                   cfg: Config) -> pd.Series | None:
    """大盘过滤也用实时价格。"""
    from .strategy import market_filter
    if index_daily is None:
        return None
    df = index_daily
    if index_intraday is not None and len(index_intraday):
        day, bar, _ = session_bar(index_intraday)
        df = merge_live(index_daily, day, bar)
    return market_filter(df, cfg)
