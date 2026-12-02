"""行情数据：CSV 读取、可选的 akshare 下载、以及用于演示的模拟数据。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

COLUMN_ALIASES = {
    "日期": "date", "交易日期": "date", "trade_date": "date", "Date": "date",
    "开盘": "open", "开盘价": "open", "Open": "open",
    "最高": "high", "最高价": "high", "High": "high",
    "最低": "low", "最低价": "low", "Low": "low",
    "收盘": "close", "收盘价": "close", "Close": "close",
    "成交量": "volume", "vol": "volume", "Volume": "volume",
    "成交额": "amount",
}
REQUIRED = ["open", "high", "low", "close", "volume"]


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns={k: v for k, v in COLUMN_ALIASES.items() if k in df.columns})
    df.columns = [str(c).lower() for c in df.columns]
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"].astype(str))
        df = df.set_index("date")
    df.index = pd.to_datetime(df.index)
    df.index.name = "date"
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError(f"数据缺少列: {missing}")
    keep = REQUIRED + (["amount"] if "amount" in df.columns else [])
    df = df[keep].astype(float).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df[df["volume"] > 0]  # 去掉停牌日


def load_csv(path: str | Path) -> pd.DataFrame:
    return normalize(pd.read_csv(path))


def load_dir(directory: str | Path) -> dict[str, pd.DataFrame]:
    """读取目录下所有 CSV，文件名（不含扩展名）作为股票代码。"""
    files = sorted(Path(directory).glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"{directory} 中没有 CSV 文件")
    return {f.stem: load_csv(f) for f in files}


def fetch_akshare(symbol: str, start: str, end: str, adjust: str = "qfq") -> pd.DataFrame:
    """通过 akshare 下载 A 股日线（需要 pip install akshare）。建议用前复权。"""
    try:
        import akshare as ak
    except ImportError as e:  # pragma: no cover
        raise ImportError("请先安装 akshare: pip install akshare") from e
    raw = ak.stock_zh_a_hist(symbol=symbol, period="daily", start_date=start,
                             end_date=end, adjust=adjust)
    return normalize(raw)


def fetch_yfinance(symbol: str, start: str, end: str | None = None) -> pd.DataFrame:
    """通过 yfinance 下载日线（需要 pip install yfinance），复权价。
    美股: AAPL、SPY；加拿大 TSX: SHOP.TO、RY.TO、XIU.TO；加密货币: BTC-USD、ETH-USD、SOL-USD。"""
    try:
        import yfinance as yf
    except ImportError as e:  # pragma: no cover
        raise ImportError("请先安装 yfinance: pip install yfinance") from e
    raw = yf.download(symbol, start=pd.Timestamp(start).strftime("%Y-%m-%d"),
                      end=pd.Timestamp(end).strftime("%Y-%m-%d") if end else None,
                      auto_adjust=True, progress=False)
    if raw is None or raw.empty:
        raise ValueError(f"{symbol}: 没有下载到数据")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    return normalize(raw.reset_index())


def fetch_akshare_index(symbol: str = "sh000300") -> pd.DataFrame:  # pragma: no cover
    import akshare as ak
    return normalize(ak.stock_zh_index_daily(symbol=symbol))


def synthetic_market(n_symbols: int = 20, n_days: int = 750, seed: int = 7,
                     start: str = "2022-01-04") -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """生成带有趋势/震荡切换的模拟行情，只用于演示和测试，不代表真实市场。"""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=n_days)
    market_drift = np.repeat(rng.choice([-0.0015, 0.0, 0.0015], size=n_days // 40 + 1), 40)[:n_days]
    market_ret = market_drift + rng.normal(0, 0.011, n_days)
    out = {}
    for i in range(n_symbols):
        regime = np.repeat(rng.choice([-0.002, 0.0, 0.0008, 0.003], size=n_days // 30 + 1,
                                      p=[0.25, 0.3, 0.25, 0.2]), 30)[:n_days]
        beta = rng.uniform(0.6, 1.4)
        ret = np.clip(regime + beta * market_ret + rng.normal(0, 0.016, n_days), -0.095, 0.095)
        close = rng.uniform(8, 60) * np.exp(np.cumsum(ret))
        prev = np.concatenate([[close[0]], close[:-1]])
        opn = prev * (1 + rng.normal(0, 0.006, n_days))
        spread = np.abs(rng.normal(0, 0.012, n_days)) * close
        high = np.maximum(opn, close) + spread * rng.uniform(0.2, 1, n_days)
        low = np.minimum(opn, close) - spread * rng.uniform(0.2, 1, n_days)
        vol = rng.lognormal(13, 0.3, n_days) * (1 + 25 * np.maximum(ret, 0))
        code = f"SIM{i:03d}"
        out[code] = pd.DataFrame({"open": opn, "high": high, "low": low, "close": close,
                                  "volume": vol}, index=pd.Index(dates, name="date"))
    idx_close = 3000 * np.exp(np.cumsum(market_ret))
    index_df = pd.DataFrame({"open": idx_close, "high": idx_close, "low": idx_close,
                             "close": idx_close, "volume": 1.0}, index=pd.Index(dates, name="date"))
    return out, index_df
