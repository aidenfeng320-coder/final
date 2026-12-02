import json

import numpy as np
import pandas as pd
import pytest

from swing_trader.backtest import Backtester
from swing_trader.config import Config, load_config
from swing_trader.data import normalize, synthetic_market
from swing_trader.risk import position_size, sell_cost
from swing_trader.scanner import review_positions, scan
from swing_trader.strategy import generate_signals


@pytest.fixture(scope="module")
def market():
    return synthetic_market(n_symbols=8, n_days=400, seed=3)


def test_signals_have_no_lookahead(market):
    data, _ = market
    cfg = Config()
    df = data["SIM000"]
    full = generate_signals(df, cfg)
    cut = generate_signals(df.iloc[:250], cfg)
    cols = ["signal", "stop", "score"]
    pd.testing.assert_frame_equal(full[cols].iloc[:250], cut[cols])


def test_signal_requires_uptrend(market):
    data, _ = market
    cfg = Config()
    for df in data.values():
        d = generate_signals(df, cfg)
        s = d[d["signal"]]
        assert (s["close"] > s["ma_mid"]).all()
        assert (s["ma_mid"] > s["ma_slow"]).all()
        assert (s["stop"] < s["close"]).all()


def test_position_size_respects_risk_and_lots():
    cfg = Config(risk_per_trade=0.01, max_position_pct=1.0, lot_size=100)
    shares = position_size(100_000, 100_000, entry=10.0, stop=9.5, cfg=cfg)
    assert shares % 100 == 0
    assert shares * 0.5 <= 1000 + 1e-9
    assert shares == 2000
    # 仓位上限
    cfg2 = Config(risk_per_trade=0.01, max_position_pct=0.1)
    assert position_size(100_000, 100_000, 10.0, 9.5, cfg2) == 1000
    # 资金不足
    assert position_size(100_000, 500, 10.0, 9.5, cfg) == 0


def test_sell_cost_includes_stamp_tax():
    cfg = Config(commission_rate=0.00025, min_commission=5, stamp_tax=0.0005)
    assert sell_cost(10.0, 10_000, cfg) == pytest.approx(25 + 50)
    assert sell_cost(10.0, 100, cfg) == pytest.approx(5 + 0.5)


def _hand_made(prices):
    """构造一个必然出突破信号的序列：长期缓慢上涨 + 最后一天放量突破。"""
    n = len(prices)
    idx = pd.bdate_range("2023-01-02", periods=n)
    close = np.array(prices, dtype=float)
    df = pd.DataFrame({"open": close, "high": close * 1.03, "low": close * 0.97,
                       "close": close, "volume": 1e6}, index=idx)
    return df


def test_t_plus_one_and_gap_stop():
    base = list(np.linspace(10, 13, 80))
    df = _hand_made(base + [13.6])
    df.iloc[-1, df.columns.get_loc("volume")] = 3e6
    df.iloc[-1, df.columns.get_loc("high")] = 13.62
    df.iloc[-1, df.columns.get_loc("low")] = 13.2
    cfg = Config(use_market_filter=False, take_profit_pct=0)
    sig = generate_signals(df, cfg)
    assert bool(sig["signal"].iloc[-1]), "最后一天应出现突破信号"
    # 第二天开盘买入，当日暴跌也不能卖（T+1），第三天跳空低开止损
    extra_idx = pd.bdate_range(df.index[-1] + pd.Timedelta(days=1), periods=2)
    extra = pd.DataFrame({"open": [13.6, 11.0], "high": [13.65, 11.1], "low": [12.0, 10.8],
                          "close": [12.9, 11.0], "volume": [1e6, 1e6]}, index=extra_idx)
    full = pd.concat([df, extra])
    res = Backtester({"X": full}, cfg).run()
    assert len(res.trades) == 1
    t = res.trades.iloc[0]
    assert str(t["entry_date"]) == str(extra_idx[0].date())
    assert str(t["exit_date"]) == str(extra_idx[1].date())
    assert t["exit_reason"] == "跳空止损"
    assert t["exit_price"] == pytest.approx(11.0 * (1 - cfg.slippage), rel=1e-6)
    assert t["r_multiple"] < -1  # 跳空导致亏损超过 1R


def test_backtest_runs_and_accounting_is_consistent(market):
    data, index_df = market
    cfg = Config()
    res = Backtester(data, cfg, index_df).run()
    assert len(res.trades) > 0
    # 全部平仓后，期末权益 = 初始资金 + 所有交易盈亏
    assert res.equity.iloc[-1] == pytest.approx(cfg.initial_capital + res.trades["pnl"].sum(), abs=1.0)
    assert res.trades["shares"].mod(cfg.lot_size).eq(0).all()
    assert (res.trades["exit_date"] >= res.trades["entry_date"]).all()


def test_max_positions_respected(market):
    data, index_df = market
    cfg = Config(max_positions=2)
    res = Backtester(data, cfg, index_df).run()
    tr = res.trades
    for day in res.equity.index:
        d = day.date()
        open_n = ((tr["entry_date"] <= d) & (tr["exit_date"] > d)).sum()
        assert open_n <= 2


def test_load_config_preset_and_override(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"preset": "conservative", "max_positions": 2}), encoding="utf-8")
    cfg = load_config(p)
    assert cfg.risk_per_trade == 0.005 and cfg.max_positions == 2
    p.write_text(json.dumps({"no_such_param": 1}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(p)


def test_normalize_chinese_columns():
    raw = pd.DataFrame({"日期": ["2024-01-03", "2024-01-02"], "开盘": [1, 1], "最高": [2, 2],
                        "最低": [0.5, 0.5], "收盘": [1.5, 1.5], "成交量": [100, 0]})
    df = normalize(raw)
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert len(df) == 1  # 成交量为 0 的停牌日被去掉


def test_scan_and_positions_review(market):
    data, _ = market
    cfg = Config()
    res = scan(data, cfg, equity=100_000)
    assert isinstance(res, pd.DataFrame)
    sym = "SIM001"
    df = data[sym]
    entry_date = df.index[-20]
    review = review_positions([{"symbol": sym, "entry_date": str(entry_date.date()),
                                "entry_price": float(df.loc[entry_date, "close"]),
                                "shares": 100, "init_stop": float(df.loc[entry_date, "close"]) * 0.93}],
                              data, cfg)
    assert review.iloc[0]["当前止损"] >= round(float(df.loc[entry_date, "close"]) * 0.93, 2)


def test_without_t_plus_one_stops_on_entry_day():
    df = _hand_made(list(np.linspace(10, 13, 80)) + [13.6])
    df.iloc[-1, df.columns.get_loc("volume")] = 3e6
    df.iloc[-1, df.columns.get_loc("high")] = 13.62
    df.iloc[-1, df.columns.get_loc("low")] = 13.2
    idx = pd.bdate_range(df.index[-1] + pd.Timedelta(days=1), periods=2)
    extra = pd.DataFrame({"open": [13.6, 11.0], "high": [13.65, 11.1], "low": [12.0, 10.8],
                          "close": [12.9, 11.0], "volume": [1e6, 1e6]}, index=idx)
    cfg = Config(use_market_filter=False, take_profit_pct=0, t_plus_one=False)
    res = Backtester({"X": pd.concat([df, extra])}, cfg).run()
    t = res.trades.iloc[0]
    assert str(t["exit_date"]) == str(idx[0].date())
    assert t["exit_reason"] == "止损/移动止损"


# ---------------- 个性化：市场规则、回撤熔断、只做回踩 ----------------
from swing_trader.risk import drawdown_risk_mult, round_lot  # noqa: E402
from swing_trader.scanner import px  # noqa: E402


def test_market_profiles():
    us = load_config(market="us", preset="personal")
    assert us.t_plus_one is False and us.price_limit == 0 and us.lot_size == 1 and us.stamp_tax == 0
    assert us.enable_breakout is False and us.enable_pullback is True
    assert us.risk_per_trade == 0.005 and us.max_positions == 3 and us.max_hold_days == 10
    crypto = load_config(market="crypto", preset="personal")
    assert crypto.periods_per_year == 365 and crypto.lot_size < 1
    assert crypto.max_position_pct == 0.33  # 风格预设覆盖市场默认
    ca = load_config(market="ca")
    assert ca.market == "ca" and ca.t_plus_one is False


def test_config_file_market_and_validation(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"market": "crypto", "preset": "personal"}), encoding="utf-8")
    assert load_config(p).market == "crypto"
    p.write_text(json.dumps({"exit_ma": "ma_99"}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(p)


def test_fractional_lots():
    assert round_lot(0.12345678, 0.000001) == pytest.approx(0.123456)
    assert round_lot(257, 100) == 200
    cfg = load_config(market="crypto")
    q = position_size(10_000, 10_000, entry=60_000, stop=57_000, cfg=cfg)
    assert 0 < q < 1
    assert q * 3_000 <= 10_000 * cfg.risk_per_trade + 1e-6


def test_drawdown_risk_mult():
    cfg = Config(dd_reduce_at=0.05, dd_reduce_factor=0.5, dd_halt_at=0.08)
    assert drawdown_risk_mult(100, 100, cfg) == 1.0
    assert drawdown_risk_mult(94, 100, cfg) == 0.5
    assert drawdown_risk_mult(91, 100, cfg) == 0.0
    assert drawdown_risk_mult(50, 100, Config()) == 1.0  # 默认不启用


def test_breaker_halts_new_entries(market):
    data, index_df = market
    base = dict(use_market_filter=False, risk_per_trade=0.03, max_position_pct=0.5)
    off = Backtester(data, Config(**base)).run()
    bt = Backtester(data, Config(**base, dd_halt_at=0.03, dd_cooldown_bars=15))
    on = bt.run()
    assert bt.halt_events, "高风险下应触发熔断"
    assert len(on.trades) < len(off.trades)
    for d in bt.halt_events:  # 熔断当日不应有新开仓
        assert not (on.trades["entry_date"] == d.date()).any()


def test_personal_preset_only_pullback(market):
    data, _ = market
    cfg = load_config(market="us", preset="personal")
    for df in data.values():
        d = generate_signals(df, cfg)
        assert not (d["setup"] == "放量突破").any()
    res = Backtester(data, replace_cfg(cfg, min_avg_amount=0)).run()
    if len(res.trades):
        assert res.trades["hold_days"].max() <= cfg.max_hold_days + 1


def replace_cfg(cfg, **kw):
    from dataclasses import replace
    return replace(cfg, **kw)


def test_price_display():
    assert px(65432.123) == 65432.12
    assert px(0.0000123456789) == pytest.approx(0.0000123457)
