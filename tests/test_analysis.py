import numpy as np
import pandas as pd
import pytest

from swing_trader.analysis import plan_metrics, simulate_outcomes, verdict


def test_plan_metrics_rr_and_size():
    p = plan_metrics(entry=100, stop=95, target=110, equity=100_000, risk_pct=0.01, lot=1)
    assert p.rr == pytest.approx(2.0)
    assert p.breakeven_winrate == pytest.approx(1 / 3)
    assert p.shares == 200 and p.risk_amount == pytest.approx(1000)
    assert p.reward_amount == pytest.approx(2000)
    with pytest.raises(ValueError):
        plan_metrics(100, 101, 110, 100_000, 0.01)


def _bars(rows):
    idx = pd.bdate_range("2024-01-01", periods=len(rows))
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)
    df["atr"] = 1.0
    return df


def test_simulate_outcomes_target_stop_timeout():
    # 样本日 0：次日开 100，第二天冲到 102.5 → 止盈（止盈 2ATR=102）
    # 样本日 3：次日开 100，当天跌到 98.9 → 止损（止损 1ATR=99）
    # 样本日 6：之后 3 根 K 线都不触发 → 到期按收盘 100.5 离场
    rows = [
        [100, 100, 100, 100], [100, 101, 99.5, 100.5], [100.5, 102.5, 100, 102],
        [100, 100, 100, 100], [100, 100.5, 98.9, 99], [99, 99, 99, 99],
        [100, 100, 100, 100], [100, 100.5, 99.5, 100], [100, 100.8, 99.6, 100.2], [100.2, 100.9, 99.7, 100.5],
    ]
    df = _bars(rows)
    mask = pd.Series(False, index=df.index)
    mask.iloc[[0, 3, 6]] = True
    res = simulate_outcomes(df, mask, stop_atr=1, target_atr=2, max_hold=3)
    assert list(res.outcomes["result"]) == ["止盈", "止损", "到期"]
    assert list(res.outcomes["r"].round(2)) == [2.0, -1.0, 0.5]
    assert res.win_rate == pytest.approx(1 / 3)
    assert res.profit_rate == pytest.approx(2 / 3)
    assert res.avg_r == pytest.approx(0.5)


def test_same_bar_both_hit_counts_as_loss_and_t_plus_one():
    rows = [[100, 100, 100, 100], [100, 103, 98, 100], [100, 100, 100, 100], [100, 100, 100, 100]]
    df = _bars(rows)
    mask = pd.Series([True, False, False, False], index=df.index)
    assert simulate_outcomes(df, mask, 1, 2, max_hold=3).outcomes["result"].iloc[0] == "止损"
    # T+1：买入当天的高低点不算，后面都不触发 → 到期
    assert simulate_outcomes(df, mask, 1, 2, max_hold=3, t_plus_one=True).outcomes["result"].iloc[0] == "到期"


def test_insufficient_data_dropped_and_verdict():
    df = _bars([[100, 100, 100, 100]] * 3)
    mask = pd.Series([False, True, True], index=df.index)
    res = simulate_outcomes(df, mask, 1, 2, max_hold=5)
    assert res.n == 0
    assert verdict(0.8, res)[0] == "bad"
    assert verdict(2.0, res)[0] == "ok"  # 样本不足
