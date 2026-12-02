"""图形界面：实时监控 + K 线图 + 买卖点标注 + 盈亏比/胜率计算器。

启动方式：
  PyCharm 里右键 run_app.py → Run（会自动打开浏览器）
  或在终端运行：streamlit run app.py
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from swing_trader.analysis import plan_metrics, simulate_outcomes, verdict
from swing_trader.backtest import Backtester
from swing_trader.config import load_config
from swing_trader.data import fetch_yfinance, load_csv
from swing_trader.scanner import px
from swing_trader.strategy import generate_signals, market_filter

ROOT = Path(__file__).resolve().parent
MARKETS = {"us": "美股", "crypto": "加密货币", "ca": "加股 TSX", "cn": "A股"}
INDEX = {"us": "SPY", "crypto": "BTC-USD", "ca": "XIU.TO", "cn": None}
DEFAULT_SYMBOL = {"us": "NVDA", "crypto": "BTC-USD", "ca": "SHOP.TO", "cn": "600519"}

st.set_page_config(page_title="右侧波段交易系统", page_icon="📈", layout="wide")


# ---------------------------------------------------------------- 数据
def data_dir(market: str) -> Path:
    return ROOT / f"data_{market}"


@st.cache_data(show_spinner=False)
def load_symbol(market: str, symbol: str, refresh_token: int) -> pd.DataFrame | None:
    path = data_dir(market) / f"{symbol}.csv"
    if refresh_token or not path.exists():
        try:
            if market == "cn":
                from swing_trader.data import fetch_akshare
                df = fetch_akshare(symbol, "20190101", pd.Timestamp.today().strftime("%Y%m%d"))
            else:
                df = fetch_yfinance(symbol, "2019-01-01")
            path.parent.mkdir(parents=True, exist_ok=True)
            df.to_csv(path)
            return df
        except Exception:
            if not path.exists():
                return None
    return load_csv(path)


@st.cache_data(show_spinner=False)
def load_index(market: str, refresh_token: int) -> pd.DataFrame | None:
    sym = INDEX[market]
    if not sym:
        return None
    for p in (ROOT / "idx" / f"{sym}.csv", data_dir(market) / f"{sym}.csv"):
        if p.exists() and not refresh_token:
            return load_csv(p)
    try:
        df = fetch_yfinance(sym, "2019-01-01")
        (ROOT / "idx").mkdir(exist_ok=True)
        df.to_csv(ROOT / "idx" / f"{sym}.csv")
        return df
    except Exception:
        return None


def get_config(market: str):
    prof = ROOT / "profiles" / f"{market}.json"
    return load_config(prof) if prof.exists() else load_config(market=market, preset="personal")


# ---------------------------------------------------------------- 侧边栏
PAGE_LIVE, PAGE_ONE = "📡 实时监控（自动算买点）", "📊 个股分析（图表 + 计算器）"
with st.sidebar:
    st.header("📈 右侧波段交易系统")
    page = st.radio("页面", [PAGE_LIVE, PAGE_ONE], index=0)
    market = st.selectbox("市场", list(MARKETS), format_func=lambda m: MARKETS[m])
    equity = st.number_input("账户总权益", min_value=100.0, value=100000.0, step=1000.0)
    if page == PAGE_ONE:
        existing = sorted(p.stem for p in data_dir(market).glob("*.csv")) if data_dir(market).exists() else []
        default = DEFAULT_SYMBOL[market]
        choice = st.selectbox("选择已下载的代码", ["（手动输入）"] + existing,
                              index=(existing.index(default) + 1) if default in existing else 0)
        typed = st.text_input("或输入代码（美股 AAPL / 加股 SHOP.TO / 币 BTC-USD）",
                              value="" if choice != "（手动输入）" else default)
        symbol = (typed.strip().upper() if typed.strip() else choice)
        if "refresh" not in st.session_state:
            st.session_state.refresh = 0
        if st.button("🔄 下载/更新最新行情", width="stretch"):
            st.session_state.refresh += 1
        lookback = st.slider("图表显示最近多少根 K 线", 60, 1500, 250, step=10)
        show_trades = st.checkbox("在图上显示系统历史买卖点（回测）", value=True)
        show_signals = st.checkbox("在图上显示买入信号", value=True)

cfg = get_config(market)

if page == PAGE_LIVE:
    from live_page import render_live
    render_live(market, cfg, equity, ROOT, INDEX[market])
    st.stop()

with st.spinner(f"加载 {symbol} 行情…"):
    df = load_symbol(market, symbol, st.session_state.refresh)
    idx_df = load_index(market, st.session_state.refresh)

if df is None or len(df) < cfg.ma_slow + 5:
    st.error(f"没有拿到 {symbol} 的行情数据。请检查代码是否正确、网络是否可用，"
             f"或把 CSV 放到 {data_dir(market)}/{symbol}.csv")
    st.stop()

mkt = market_filter(idx_df, cfg) if idx_df is not None else None
sig = generate_signals(df, cfg, mkt)
last = sig.iloc[-1]
up_color, down_color = ("#e5383b", "#2a9d8f") if market == "cn" else ("#2a9d8f", "#e5383b")

# ---------------------------------------------------------------- 顶部概览
st.title(f"{symbol}  ·  {MARKETS[market]}")
c1, c2, c3, c4, c5 = st.columns(5)
chg = last["close"] / last["prev_close"] - 1 if pd.notna(last["prev_close"]) else 0
c1.metric("最新收盘", px(last["close"]), f"{chg:+.2%}")
c2.metric("日期", str(sig.index[-1].date()))
c3.metric("ATR(14)", px(last["atr"]), f"{last['atr'] / last['close']:.1%} 日波动", delta_color="off")
trend_ok = bool(last["close"] > last["ma_mid"] > last["ma_slow"])
c4.metric("趋势", "多头 ✅" if trend_ok else "非多头 ⛔")
mkt_ok = bool(mkt.iloc[-1]) if mkt is not None else None
c5.metric("大盘过滤", "—" if mkt_ok is None else ("通过 ✅" if mkt_ok else "不通过 ⛔"),
          INDEX[market] or None, delta_color="off")
if bool(last["signal"]):
    st.success(f"🔔 今日出现买入信号：{last['setup']}。系统建议止损 {px(last['stop'])}")
else:
    st.info("今日没有买入信号。下面的计算器仍可评估你自己的交易计划。")

# ---------------------------------------------------------------- 计算器
st.subheader("🧮 交易计划计算器")
k = f"{market}-{symbol}"
default_entry = float(last["close"])
default_stop = float(last["stop"]) if pd.notna(last["stop"]) and last["stop"] < default_entry \
    else default_entry - 2 * float(last["atr"])
default_target = default_entry + 2 * (default_entry - default_stop)
step = max(float(px(default_entry * 0.001)), 1e-8)

i1, i2, i3, i4 = st.columns(4)
entry = i1.number_input("买入价", value=float(px(default_entry)), step=step, format="%.6g", key=k + "e")
stop = i2.number_input("止损价", value=float(px(default_stop)), step=step, format="%.6g", key=k + "s")
target = i3.number_input("止盈价", value=float(px(default_target)), step=step, format="%.6g", key=k + "t")
max_hold = i4.number_input("最长持有（K线数）", 1, 60, int(cfg.max_hold_days or 10), key=k + "h")

plan = None
try:
    plan = plan_metrics(entry, stop, target, equity, cfg.risk_per_trade, cfg.lot_size, cfg.max_position_pct)
except ValueError as e:
    st.error(str(e))

if plan:
    atr_now = float(last["atr"])
    stop_atr, target_atr = plan.risk_per_share / atr_now, plan.reward_per_share / atr_now
    fee_frac = 2 * cfg.commission_rate + cfg.stamp_tax + 2 * cfg.slippage
    cost_r = fee_frac * entry / plan.risk_per_share
    est_sig = simulate_outcomes(sig, sig["signal"], stop_atr, target_atr, int(max_hold),
                                cfg.t_plus_one, cost_r)
    est_all = simulate_outcomes(sig, sig["atr"].notna(), stop_atr, target_atr, int(max_hold),
                                cfg.t_plus_one, cost_r)
    main_est = est_sig if est_sig.n >= 20 else est_all
    main_label = "系统信号日" if main_est is est_sig else "全部交易日（信号样本不足）"

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("盈亏比", f"{plan.rr:.2f} : 1")
    m2.metric("打平所需胜率", f"{plan.breakeven_winrate:.0%}")
    m3.metric("估算胜率", f"{main_est.profit_rate:.0%}" if main_est.n else "—",
              f"样本 {main_est.n} 个", delta_color="off",
              help=f"历史上用同样的止损止盈，最终赚钱的比例（其中触及止盈 {main_est.win_rate:.0%}）。"
                   f"样本来源：{main_label}")
    m4.metric("期望值 / 笔", f"{main_est.avg_r:+.2f} R" if main_est.n else "—",
              f"≈ {main_est.avg_r * plan.risk_amount:+,.0f}" if main_est.n else None)
    m5.metric("止损幅度", f"-{plan.stop_pct:.1%}", f"{stop_atr:.1f} ATR", delta_color="off")
    m6.metric("止盈幅度", f"+{plan.target_pct:.1%}", f"{target_atr:.1f} ATR", delta_color="off")

    n1, n2, n3, n4 = st.columns(4)
    unit = "股" if cfg.lot_size >= 1 else "个"
    n1.metric(f"建议数量（每笔风险 {cfg.risk_per_trade:.2%}）", f"{plan.shares:g} {unit}")
    n2.metric("仓位金额", f"{plan.position_value:,.0f}", f"{plan.position_value / equity:.0%} 仓位",
              delta_color="off")
    n3.metric("止损亏损", f"-{plan.risk_amount:,.0f}")
    n4.metric("止盈盈利", f"+{plan.reward_amount:,.0f}")

    level, msg = verdict(plan.rr, main_est)
    {"good": st.success, "ok": st.warning, "bad": st.error}[level]("结论：" + msg)

    with st.expander("胜率是怎么算的？查看详细统计"):
        st.markdown(
            f"把你的止损（{stop_atr:.2f} ATR）和止盈（{target_atr:.2f} ATR）按当前波动换算成 ATR 倍数，"
            f"在 {symbol} 的历史上，从每个样本日次日开盘买入，最多持有 {int(max_hold)} 根 K 线，"
            "看先碰到止盈还是止损（同一根 K 线都碰到按止损算），到期未触发按收盘价离场。已扣除手续费和滑点。"
            "\n\n**打平所需胜率**只在「要么止盈、要么止损」时成立；有到期离场时，以**期望值**为准："
            "期望 > 0 表示长期做下去是赚钱的。"
            "\n\n⚠️ 这是历史统计，不是对未来的保证；样本少于 20 个时参考价值很低。")
        comp = pd.DataFrame([
            {"样本": name, "样本数": e.n, "胜率(赚钱)": f"{e.profit_rate:.0%}",
             "触及止盈": f"{e.win_rate:.0%}", "触及止损": f"{e.loss_rate:.0%}",
             "到期离场": f"{e.timeout_rate:.0%}", "期望(R/笔)": round(e.avg_r, 2),
             "平均持有K线": round(e.avg_bars, 1)}
            for name, e in [("系统信号日", est_sig), ("全部交易日", est_all)]])
        st.dataframe(comp, hide_index=True, width="stretch")
        if main_est.n:
            hist = go.Figure(go.Histogram(x=main_est.outcomes["r"], nbinsx=30, marker_color="#457b9d"))
            hist.update_layout(height=250, margin=dict(l=10, r=10, t=30, b=10),
                               title=f"每笔结果分布（R 倍数，{main_label}）")
            st.plotly_chart(hist, width="stretch")

# ---------------------------------------------------------------- K 线图
st.subheader("📊 K 线图")
view = sig.iloc[-lookback:]
fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.78, 0.22], vertical_spacing=0.02)
fig.add_trace(go.Candlestick(x=view.index, open=view["open"], high=view["high"], low=view["low"],
                             close=view["close"], name="K线", increasing_line_color=up_color,
                             decreasing_line_color=down_color), row=1, col=1)
for col, name, color in [("ma_fast", f"MA{cfg.ma_fast}", "#f4a261"),
                         ("ma_mid", f"MA{cfg.ma_mid}", "#457b9d"),
                         ("ma_slow", f"MA{cfg.ma_slow}", "#9b5de5")]:
    fig.add_trace(go.Scatter(x=view.index, y=view[col], name=name, line=dict(width=1.3, color=color)),
                  row=1, col=1)

if show_signals:
    s = view[view["signal"]]
    fig.add_trace(go.Scatter(
        x=s.index, y=s["low"] - 0.6 * s["atr"], mode="markers", name="买入信号",
        marker=dict(symbol="triangle-up", size=13, color="#ffb703", line=dict(width=1, color="#333")),
        customdata=s[["setup", "close", "stop"]].to_numpy(),
        hovertemplate="%{x|%Y-%m-%d}<br>买入信号：%{customdata[0]}<br>收盘 %{customdata[1]:.4g}"
                      "<br>建议止损 %{customdata[2]:.4g}<extra></extra>"), row=1, col=1)

trades = pd.DataFrame()
if show_trades:
    bt_cfg = replace(cfg, max_positions=1, max_position_pct=1.0, initial_capital=equity)
    res = Backtester({symbol: df}, bt_cfg, idx_df).run()
    trades = res.trades
    if len(trades):
        t = trades.copy()
        t["entry_date"] = pd.to_datetime(t["entry_date"])
        t["exit_date"] = pd.to_datetime(t["exit_date"])
        t = t[t["exit_date"] >= view.index[0]]
        fig.add_trace(go.Scatter(
            x=t["entry_date"], y=t["entry_price"], mode="markers", name="系统买入",
            marker=dict(symbol="arrow-up", size=14, color="#1d3557"),
            customdata=t[["setup", "entry_price"]].to_numpy(),
            hovertemplate="%{x|%Y-%m-%d} 买入<br>%{customdata[0]} @ %{customdata[1]:.4g}<extra></extra>"),
            row=1, col=1)
        colors = ["#2a9d8f" if p > 0 else "#e5383b" for p in t["pnl"]]
        fig.add_trace(go.Scatter(
            x=t["exit_date"], y=t["exit_price"], mode="markers", name="系统卖出",
            marker=dict(symbol="x", size=11, color=colors, line=dict(width=1)),
            customdata=t[["exit_reason", "exit_price", "r_multiple", "return_pct"]].to_numpy(),
            hovertemplate="%{x|%Y-%m-%d} 卖出：%{customdata[0]}<br>@ %{customdata[1]:.4g}"
                          "<br>%{customdata[2]:+.2f}R  (%{customdata[3]:+.1%})<extra></extra>"),
            row=1, col=1)

if plan:
    x0 = view.index[max(0, len(view) - 40)]
    for y, name, color, dash in [(plan.target, "止盈", "#2a9d8f", "dash"), (plan.entry, "买入", "#1d3557", "solid"),
                                 (plan.stop, "止损", "#e5383b", "dash")]:
        fig.add_shape(type="line", x0=x0, x1=view.index[-1], y0=y, y1=y, line=dict(color=color, dash=dash, width=1.5),
                      row=1, col=1)
        fig.add_annotation(x=view.index[-1], y=y, text=f"{name} {px(y)}", showarrow=False, xanchor="left",
                           font=dict(color=color, size=12), row=1, col=1)
    fig.add_shape(type="rect", x0=x0, x1=view.index[-1], y0=plan.entry, y1=plan.target,
                  fillcolor="rgba(42,157,143,0.10)", line_width=0, row=1, col=1)
    fig.add_shape(type="rect", x0=x0, x1=view.index[-1], y0=plan.stop, y1=plan.entry,
                  fillcolor="rgba(229,56,59,0.10)", line_width=0, row=1, col=1)

vol_colors = [up_color if c >= o else down_color for o, c in zip(view["open"], view["close"])]
fig.add_trace(go.Bar(x=view.index, y=view["volume"], name="成交量", marker_color=vol_colors, showlegend=False),
              row=2, col=1)
gaps = [] if market == "crypto" else [dict(bounds=["sat", "mon"])]
fig.update_xaxes(rangeslider_visible=False, rangebreaks=gaps)
fig.update_layout(height=720, margin=dict(l=10, r=90, t=10, b=10), hovermode="x unified",
                  legend=dict(orientation="h", y=1.02, x=0), dragmode="pan")
st.plotly_chart(fig, width="stretch", config={"scrollZoom": True})
st.caption("▲黄色三角 = 买入信号（收盘出信号、次日开盘买）；↑深蓝箭头 = 系统实际买入；"
           "✕ = 系统卖出（绿赚红亏）。右侧色块 = 你的计划：绿色为盈利区，红色为亏损区。滚轮缩放、拖动平移。")

# ---------------------------------------------------------------- 回测明细
if show_trades and len(trades):
    st.subheader(f"📋 {symbol} 单独回测（只交易这一只）")
    st_ = res.stats
    b1, b2, b3, b4, b5 = st.columns(5)
    b1.metric("交易次数", st_.get("交易次数", 0))
    b2.metric("胜率", f"{st_.get('胜率', 0):.0%}")
    b3.metric("平均R", f"{st_.get('平均R倍数', 0):+.2f}")
    b4.metric("总收益", f"{st_.get('总收益率', 0):+.1%}")
    b5.metric("最大回撤", f"{st_.get('最大回撤', 0):.1%}")
    show = trades.rename(columns={
        "setup": "形态", "entry_date": "买入日", "exit_date": "卖出日", "entry_price": "买入价",
        "exit_price": "卖出均价", "shares": "数量", "pnl": "盈亏", "return_pct": "收益率",
        "r_multiple": "R倍数", "hold_days": "持有", "exit_reason": "离场原因"}).drop(columns=["symbol"])
    st.dataframe(show.iloc[::-1].style.format({"收益率": "{:+.1%}", "R倍数": "{:+.2f}", "盈亏": "{:+,.0f}",
                                               "买入价": px, "卖出均价": px, "数量": "{:g}"}),
                 hide_index=True, width="stretch")
