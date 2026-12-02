"""交易系统参数。所有参数都可以通过 JSON 配置文件覆盖，实现"量身定制"。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path


@dataclass(frozen=True)
class Config:
    # ---------- 账户与风控 ----------
    initial_capital: float = 100_000.0
    risk_per_trade: float = 0.01          # 每笔交易最多亏损账户权益的 1%
    max_positions: int = 4                # 最大同时持仓数
    max_position_pct: float = 0.30        # 单只股票最大仓位占比
    max_entry_gap: float = 0.03           # 次日开盘高开超过 3% 放弃追买

    # ---------- 回撤熔断 ----------
    dd_reduce_at: float = 0.0             # 账户从高点回撤超过该比例时，每笔风险打折；0 表示关闭
    dd_reduce_factor: float = 0.5         # 打折系数
    dd_halt_at: float = 0.0               # 回撤超过该比例时暂停开新仓；0 表示关闭
    dd_cooldown_bars: int = 10            # 暂停的 K 线数，之后以当时权益为新高点重新开始

    # ---------- 市场规则 (默认 A 股，可用 market 参数切换) ----------
    market: str = "cn"                    # cn / us / ca / crypto
    periods_per_year: int = 252           # 年化用：股票 252，加密货币 365
    lot_size: float = 100                 # 最小交易单位：A股 100，美股/加股 1，加密货币 0.000001
    t_plus_one: bool = True               # T+1：买入当日不能卖出
    price_limit: float = 0.10             # 涨跌停幅度，用于判断一字板无法成交；0 表示不限制
    commission_rate: float = 0.00025      # 佣金费率 (双向)
    min_commission: float = 5.0           # 最低佣金
    stamp_tax: float = 0.0005             # 印花税 (仅卖出)
    slippage: float = 0.001               # 滑点

    # ---------- 指标参数 ----------
    ma_fast: int = 10
    ma_mid: int = 20
    ma_slow: int = 60
    atr_period: int = 14
    breakout_lookback: int = 20           # 突破 N 日新高
    volume_lookback: int = 20
    swing_low_lookback: int = 10          # 用于结构止损的前低回看天数
    ma_slope_lookback: int = 5            # 中期均线需高于 N 天前（向上）

    # ---------- 入场条件 (右侧确认) ----------
    enable_breakout: bool = True          # 形态A：放量突破
    enable_pullback: bool = True          # 形态B：回踩均线后再转强
    breakout_volume_ratio: float = 1.5    # 突破日量能 >= 均量 1.5 倍
    pullback_volume_ratio: float = 1.0
    pullback_ma: str = "ma_mid"           # 回踩哪条均线：ma_fast(MA10) / ma_mid(MA20)
    pullback_touch_pct: float = 0.02      # 回踩至均线 2% 以内算有效回踩
    pullback_window: int = 5              # 最近 N 日内出现过回踩
    strong_close_pct: float = 0.6         # 收盘位于当日振幅上部 60% 以上
    max_extension_atr: float = 3.0        # 收盘价离中期均线不超过 3 个 ATR（防止追高）
    min_price: float = 2.0
    min_avg_amount: float = 0.0           # 最低日均成交额过滤（元），0 表示不过滤
    use_market_filter: bool = True        # 有指数数据时，指数在均线上方才开仓
    market_ma: int = 20

    # ---------- 出场与止损 ----------
    stop_atr_mult: float = 2.0            # 初始止损 = 入场 - 2ATR（或前低，取更近者）
    min_stop_atr: float = 1.0             # 止损距离至少 1 ATR，避免被噪音扫掉
    breakeven_r: float = 1.0              # 浮盈 1R 后止损上移到保本
    trail_atr_mult: float = 3.0           # 吊灯止损：最高价 - 3ATR
    take_profit_r: float = 2.0            # 到达 2R 先止盈一部分
    take_profit_pct: float = 0.5          # 止盈比例 50%
    exit_ma: str = "ma_mid"               # 收盘跌破哪条均线次日离场：ma_fast / ma_mid / none
    time_stop_days: int = 8               # 持仓 N 天仍未走出 time_stop_min_r 则离场
    time_stop_min_r: float = 0.5
    max_hold_days: int = 30               # 波段最长持有天数，0 表示不限

    def to_dict(self) -> dict:
        return asdict(self)


# 市场规则
MARKETS: dict[str, dict] = {
    "cn": {},
    # 美股：T+0，无涨跌停，零佣金券商为主（如用 IBKR 可设 commission_rate / min_commission）
    "us": dict(market="us", lot_size=1, t_plus_one=False, price_limit=0.0, commission_rate=0.0,
               min_commission=0.0, stamp_tax=0.0, slippage=0.001, min_price=5.0,
               min_avg_amount=20_000_000),
    # 加拿大 TSX：T+0，无涨跌停，Wealthsimple/Questrade 股票交易免佣
    "ca": dict(market="ca", lot_size=1, t_plus_one=False, price_limit=0.0, commission_rate=0.0,
               min_commission=0.0, stamp_tax=0.0, slippage=0.0015, min_price=2.0,
               min_avg_amount=2_000_000),
    # 加密货币：7x24，365 根日线/年，可买小数份额，taker 费约 0.1%
    "crypto": dict(market="crypto", lot_size=0.000001, t_plus_one=False, price_limit=0.0,
                   commission_rate=0.001, min_commission=0.0, stamp_tax=0.0, slippage=0.0015,
                   min_price=0.0, min_avg_amount=0.0, periods_per_year=365,
                   max_position_pct=0.25),
}

# 预设风格，方便快速选择
PRESETS: dict[str, dict] = {
    # 为你定制：资金 10 万以内、回撤 ≤10%、持有 3-10 天、只做回踩转强
    "personal": dict(risk_per_trade=0.005, max_positions=3, max_position_pct=0.33,
                     enable_breakout=False, enable_pullback=True,
                     stop_atr_mult=1.8, min_stop_atr=1.0, breakeven_r=1.0,
                     trail_atr_mult=2.5, take_profit_r=1.5, take_profit_pct=0.5,
                     exit_ma="ma_fast", time_stop_days=5, time_stop_min_r=0.5, max_hold_days=10,
                     dd_reduce_at=0.05, dd_reduce_factor=0.5, dd_halt_at=0.08, dd_cooldown_bars=10),
    "conservative": dict(risk_per_trade=0.005, max_positions=3, max_position_pct=0.25,
                         breakout_volume_ratio=1.8, stop_atr_mult=1.8, trail_atr_mult=2.5,
                         take_profit_r=1.5, max_extension_atr=2.5),
    "balanced": {},
    "aggressive": dict(risk_per_trade=0.02, max_positions=5, max_position_pct=0.40,
                       breakout_volume_ratio=1.3, stop_atr_mult=2.5, trail_atr_mult=3.5,
                       take_profit_r=3.0, take_profit_pct=0.33, max_hold_days=45),
}


def load_config(path: str | Path | None = None, preset: str | None = None,
                market: str | None = None) -> Config:
    """加载配置：默认值 <- 市场规则 <- 预设风格 <- JSON 文件。
    JSON 文件中可以写 "market" 和 "preset" 字段；命令行参数优先。"""
    overrides: dict = {}
    if path:
        with open(path, encoding="utf-8") as f:
            overrides = json.load(f)
    preset = preset or overrides.pop("preset", None) or "balanced"
    market = market or overrides.get("market") or "cn"
    overrides.pop("preset", None)
    overrides.pop("market", None)
    if preset not in PRESETS:
        raise ValueError(f"未知预设 {preset!r}，可选: {', '.join(PRESETS)}")
    if market not in MARKETS:
        raise ValueError(f"未知市场 {market!r}，可选: {', '.join(MARKETS)}")
    valid = {f.name for f in fields(Config)}
    merged = {**MARKETS[market], "market": market, **PRESETS[preset],
              **{k: v for k, v in overrides.items() if not k.startswith("_")}}
    unknown = set(merged) - valid
    if unknown:
        raise ValueError(f"配置中有未知参数: {', '.join(sorted(unknown))}")
    cfg = replace(Config(), **merged)
    if cfg.exit_ma not in ("ma_fast", "ma_mid", "none"):
        raise ValueError("exit_ma 只能是 ma_fast / ma_mid / none")
    if cfg.pullback_ma not in ("ma_fast", "ma_mid"):
        raise ValueError("pullback_ma 只能是 ma_fast / ma_mid")
    return cfg
