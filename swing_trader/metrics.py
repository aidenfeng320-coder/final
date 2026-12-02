"""绩效统计。"""

from __future__ import annotations

import numpy as np
import pandas as pd


def performance(equity: pd.Series, trades: pd.DataFrame, initial_capital: float,
                periods_per_year: int = 252) -> dict:
    res: dict = {}
    if equity.empty:
        return res
    final = float(equity.iloc[-1])
    res["期末权益"] = round(final, 2)
    res["总收益率"] = final / initial_capital - 1
    years = max(len(equity) / periods_per_year, 1e-9)
    res["年化收益率"] = (final / initial_capital) ** (1 / years) - 1 if final > 0 else -1.0
    dd = equity / equity.cummax() - 1
    res["最大回撤"] = float(dd.min())
    rets = equity.pct_change().dropna()
    res["夏普比率"] = float(rets.mean() / rets.std() * np.sqrt(periods_per_year)) if rets.std() > 0 else 0.0
    res["卡玛比率"] = res["年化收益率"] / abs(res["最大回撤"]) if res["最大回撤"] < 0 else float("nan")

    res["交易次数"] = int(len(trades))
    if len(trades):
        wins = trades[trades["pnl"] > 0]
        losses = trades[trades["pnl"] <= 0]
        res["胜率"] = len(wins) / len(trades)
        res["平均盈利"] = float(wins["pnl"].mean()) if len(wins) else 0.0
        res["平均亏损"] = float(losses["pnl"].mean()) if len(losses) else 0.0
        gross_loss = -losses["pnl"].sum()
        res["盈亏比(总盈利/总亏损)"] = float(wins["pnl"].sum() / gross_loss) if gross_loss > 0 else float("inf")
        res["平均R倍数"] = float(trades["r_multiple"].mean())
        res["平均持有天数"] = float(trades["hold_days"].mean())
        res["最大连续亏损次数"] = _max_streak(trades["pnl"] <= 0)
    return res


def _max_streak(flags: pd.Series) -> int:
    best = cur = 0
    for f in flags:
        cur = cur + 1 if f else 0
        best = max(best, cur)
    return best


def format_report(res: dict) -> str:
    pct_keys = {"总收益率", "年化收益率", "最大回撤", "胜率"}
    lines = []
    for k, v in res.items():
        if k in pct_keys:
            lines.append(f"  {k:<14} {v:>10.2%}")
        elif isinstance(v, float):
            lines.append(f"  {k:<14} {v:>10.2f}")
        else:
            lines.append(f"  {k:<14} {v:>10}")
    return "\n".join(lines)
