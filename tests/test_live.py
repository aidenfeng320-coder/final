import numpy as np
import pandas as pd
import pytest

from swing_trader.config import load_config
from swing_trader.data import synthetic_market
from swing_trader.live import (_signal_if_close, evaluate, merge_live, session_bar,
                               trigger_range)
from swing_trader.strategy import generate_signals


@pytest.fixture(scope="module")
def setup():
    data, _ = synthetic_market(n_symbols=6, n_days=500, seed=21)
    cfg = load_config(market="us", preset="personal")
    from dataclasses import replace
    cfg = replace(cfg, min_avg_amount=0, use_market_filter=False)
    return data, cfg


def test_live_signal_matches_backtest_signal(setup):
    data, cfg = setup
    checked = hits = 0
    for df in data.values():
        full = generate_signals(df, cfg)
        for t in range(300, 500, 7):
            base = df.iloc[: t + 1]
            ok, _ = _signal_if_close(base, float(df["close"].iloc[t]), cfg, None)
            assert ok == bool(full["signal"].iloc[t])
            checked += 1
            hits += ok
    assert checked > 100 and hits > 0


def test_trigger_range_brackets_signal_days(setup):
    data, cfg = setup
    found = 0
    for df in data.values():
        full = generate_signals(df, cfg)
        days = np.flatnonzero(full["signal"].to_numpy())
        for t in days[days > 300][:3]:
            base = df.iloc[: t + 1]
            lo, hi = trigger_range(base, cfg)
            c = float(df["close"].iloc[t])
            assert lo is not None and lo <= c * 1.0001 and hi >= c * 0.9999
            assert _signal_if_close(base, lo, cfg, None)[0]
            found += 1
    assert found > 0


def test_session_bar_and_merge():
    idx = pd.date_range("2024-03-05 09:30", periods=4, freq="5min", tz="America/New_York")
    idx = idx.append(pd.date_range("2024-03-06 09:30", periods=3, freq="5min", tz="America/New_York"))
    intra = pd.DataFrame({"open": [1, 2, 3, 4, 10, 11, 12], "high": [2, 3, 4, 5, 12, 15, 13],
                          "low": [0.5, 1, 2, 3, 9, 10, 8], "close": [2, 3, 4, 5, 11, 12, 12.5],
                          "volume": [10] * 7}, index=idx)
    day, bar, n = session_bar(intra)
    assert day == pd.Timestamp("2024-03-06") and n == 3
    assert bar == dict(open=10, high=15, low=8, close=12.5, volume=30)
    daily = pd.DataFrame({"open": [1, 1], "high": [1, 1], "low": [1, 1], "close": [1, 1],
                          "volume": [5, 5]}, index=pd.to_datetime(["2024-03-05", "2024-03-06"]))
    m = merge_live(daily, day, bar, volume_scale=26)
    assert len(m) == 2 and m["close"].iloc[-1] == 12.5 and m["volume"].iloc[-1] == 30 * 26


def test_evaluate_statuses(setup):
    data, cfg = setup
    statuses = set()
    for sym, df in data.items():
        for t in range(320, 500, 15):
            r = evaluate(sym, df.iloc[: t + 1], None, cfg, 100_000)
            statuses.add(r.status)
            if r.status == "已触发":
                assert r.stop is not None and r.stop < r.price and r.shares > 0
            if r.status in ("接近", "等待"):
                assert r.trigger > r.price
    assert "已触发" in statuses and len(statuses) >= 3
