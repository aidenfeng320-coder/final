"""实时监控页面：自选股列表自动刷新，实时计算买入触发价、止损、仓位。"""

from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from swing_trader.live import evaluate, fetch_daily, fetch_intraday, live_market_ok

DEFAULT_WATCH = {
    "us": "NVDA,AAPL,MSFT,AMZN,META,GOOGL,TSLA,AMD,AVGO,NFLX,PLTR,UBER,COST,JPM,LLY,QQQ",
    "crypto": "BTC-USD,ETH-USD,SOL-USD,XRP-USD,BNB-USD,DOGE-USD,LINK-USD,AVAX-USD,ADA-USD",
    "ca": "SHOP.TO,RY.TO,TD.TO,CNQ.TO,ENB.TO,CP.TO,CSU.TO,AEM.TO,BN.TO",
}
STATUS_ORDER = {"已触发": 0, "接近": 1, "等待放量": 2, "等待": 3, "等待回踩": 4, "涨过头": 5, "趋势不符": 6,
                "数据不足": 7}
STATUS_ICON = {"已触发": "🟢 已触发", "接近": "🟡 接近", "等待": "⚪ 等待突破", "等待放量": "🟣 等待放量", "等待回踩": "🔵 等待回踩",
               "涨过头": "🟠 涨过头", "趋势不符": "⛔ 趋势不符", "数据不足": "— 数据不足"}
DELAY_NOTE = {"us": "美股报价接近实时", "crypto": "加密货币 7×24 实时",
              "ca": "加股报价通常延迟约 15 分钟", "cn": "A 股暂不支持实时"}


@st.cache_data(ttl=1800, show_spinner=False)
def _daily(symbols: tuple[str, ...]):
    return fetch_daily(list(symbols))


@st.cache_data(ttl=20, show_spinner=False)
def _intraday(symbols: tuple[str, ...], bucket: int):
    return fetch_intraday(list(symbols))


def fmt_price(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    v = float(v)
    if abs(v) >= 100:
        return f"{v:,.2f}"
    if abs(v) >= 1:
        return f"{v:.3f}"
    return f"{v:.6g}"


def _blank(fmt: str):
    return lambda v: "" if v is None or (isinstance(v, float) and pd.isna(v)) else fmt.format(v)


def _watch_file(root: Path, market: str) -> Path:
    return root / f"watchlist_{market}.txt"


def render_live(market: str, cfg, equity: float, root: Path, index_symbol: str | None):
    st.title("📡 实时监控 · 自动计算买入点")
    if market == "cn":
        st.warning("A 股暂不支持实时监控（数据源限制）。请切换到 美股 / 加密货币 / 加股。")
        return

    wf = _watch_file(root, market)
    saved = wf.read_text(encoding="utf-8").strip() if wf.exists() else DEFAULT_WATCH[market]
    with st.expander("⚙️ 自选列表与刷新设置", expanded=False):
        text = st.text_area("自选代码（逗号分隔）", saved, height=80, key=f"watch-{market}")
        a, b, c = st.columns(3)
        interval = a.selectbox("自动刷新间隔", [15, 30, 60, 120, 300], index=2,
                               format_func=lambda x: f"{x} 秒")
        auto = b.toggle("自动刷新", value=True)
        near = c.slider("距触发价多少以内算「接近」", 0.5, 5.0, 2.0, 0.5, format="%.1f%%") / 100
        if st.button("💾 保存自选列表"):
            wf.write_text(text, encoding="utf-8")
            st.success("已保存")
    symbols = tuple(dict.fromkeys(s.strip().upper() for s in text.split(",") if s.strip()))
    if not symbols:
        st.info("请先填写自选代码。")
        return

    st.caption(
        f"系统规则基于**日线收盘**：盘中显示的是「如果今天就以现价收盘」的判断，收盘前可能变化。"
        f"{DELAY_NOTE.get(market, '')}。")

    run_every = f"{interval}s" if auto else None

    @st.fragment(run_every=run_every)
    def panel():
        all_syms = tuple(symbols) + ((index_symbol,) if index_symbol and index_symbol not in symbols else ())
        try:
            with st.spinner("获取最新行情…"):
                daily = _daily(all_syms)
                intra = _intraday(all_syms, int(time.time() // max(interval - 5, 10)))
        except Exception as e:  # 网络问题等
            st.error(f"获取行情失败：{e}")
            return
        mok = None
        if cfg.use_market_filter and index_symbol in daily:
            mok = live_market_ok(daily[index_symbol], intra.get(index_symbol), cfg)

        rows, results = [], {}
        for s in symbols:
            if s not in daily:
                rows.append({"代码": s, "状态": STATUS_ICON["数据不足"]})
                continue
            r = evaluate(s, daily[s], intra.get(s), cfg, equity, mok, market, near)
            results[s] = r
            rows.append({
                "代码": s, "现价": r.price, "涨跌": r.change, "状态": STATUS_ICON[r.status],
                "触发价(收盘站上)": r.trigger,
                "距离": r.distance,
                "追高上限": r.upper,
                "止损价": r.stop,
                f"{cfg.take_profit_r:g}R 目标": r.target,
                "建议数量": r.shares or None,
                "量比(预估)": round(r.vol_ratio, 2) if r.vol_ratio else None,
                "_order": STATUS_ORDER.get(r.status, 9),
            })
        table = pd.DataFrame(rows)
        table = table.sort_values(["_order", "距离"], na_position="last").drop(columns="_order")

        # 顶部状态
        last_t = max((r.time for r in results.values() if r.time is not None), default=None)
        mkt_txt = "—"
        if mok is not None and len(mok):
            mkt_txt = "通过 ✅" if bool(mok.iloc[-1]) else "不通过 ⛔（暂停开新仓）"
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("最后行情时间", last_t.strftime("%m-%d %H:%M") if last_t is not None else "—")
        k2.metric(f"大盘过滤（{index_symbol}）", mkt_txt)
        n_trig = sum(r.status == "已触发" for r in results.values())
        n_near = sum(r.status == "接近" for r in results.values())
        k3.metric("已触发 / 接近", f"{n_trig} / {n_near}")
        k4.metric("刷新", time.strftime("%H:%M:%S"), f"每 {interval} 秒" if auto else "手动",
                  delta_color="off")
        if last_t is not None and market != "crypto":
            age = pd.Timestamp.now(tz=last_t.tz) - last_t if last_t.tz else pd.Timedelta(0)
            if age > pd.Timedelta(minutes=30):
                st.info("当前休市：显示的是最近一个交易日收盘后的结果（就是系统的正式信号）。")

        # 新触发提醒
        prev = st.session_state.get(f"triggered-{market}", set())
        now_trig = {s for s, r in results.items() if r.status == "已触发"}
        for s in now_trig - prev:
            st.toast(f"🟢 {s} 触发买入条件！", icon="🔔")
        st.session_state[f"triggered-{market}"] = now_trig

        def color(row):
            st_ = str(row["状态"])
            bg = "#d8f3dc" if "已触发" in st_ else "#fff3bf" if "接近" in st_ else ""
            return [f"background-color: {bg}" if bg else ""] * len(row)

        fmts = {"现价": fmt_price, "触发价(收盘站上)": fmt_price, "追高上限": fmt_price, "止损价": fmt_price,
                f"{cfg.take_profit_r:g}R 目标": fmt_price, "涨跌": _blank("{:+.2%}"),
                "距离": _blank("{:+.2%}"), "建议数量": _blank("{:g}"), "量比(预估)": _blank("{:.2f}")}
        shown = table.copy().astype(object)
        for col, f in fmts.items():
            if col in shown:
                shown[col] = [f(v) for v in shown[col]]
        shown = shown.fillna("")
        st.dataframe(shown.style.apply(color, axis=1), hide_index=True, width="stretch",
                     height=min(42 + 35 * len(shown), 640))

        with st.expander("每个状态是什么意思？怎么下单？"):
            st.markdown(f"""
- **🟢 已触发**：以现价收盘就满足全部买入条件。保守做法：等收盘确认，次日开盘买（回测验证过的方式）；
  积极做法：收盘前几分钟确认仍满足再买。
- **🟡 接近 / ⚪ 等待突破**：趋势和回踩条件已具备，只差价格。**收盘站上「触发价」就出信号**，
  可以在券商设「触发价」条件单提醒。
- **🟣 等待放量**：价格条件基本具备，但成交量不足（量比需 ≥ {cfg.pullback_volume_ratio:g}）。
  放量并收盘站上「触发价」才算信号。
- **🔵 等待回踩**：多头趋势，但最近没有回踩到 MA{cfg.ma_mid if cfg.pullback_ma == 'ma_mid' else cfg.ma_fast} 附近，耐心等。
- **🟠 涨过头**：离均线太远（超过 {cfg.max_extension_atr:g} 倍 ATR），追高风险大，不买。
- **⛔ 趋势不符**：MA{cfg.ma_mid} 不在 MA{cfg.ma_slow} 之上，不是右侧做多的时机。
- **止损价 / 建议数量** 按「触发价买入」计算，每笔最多亏账户 {cfg.risk_per_trade:.2%}。买入后立刻设止损单。
""")

        # 单只实时图
        chartable = [s for s in table["代码"] if s in intra]
        if not chartable:
            return
        pick = st.selectbox("查看盘中走势", chartable, key=f"pick-{market}")
        r = results.get(pick)
        df = intra[pick]
        idx = df.index.tz_localize(None) if df.index.tz is not None else df.index
        day = idx.normalize()
        sess = df[day == day[-1]] if market != "crypto" else df.iloc[-288:]
        fig = go.Figure(go.Candlestick(x=sess.index, open=sess["open"], high=sess["high"], low=sess["low"],
                                       close=sess["close"], name=pick,
                                       increasing_line_color="#2a9d8f", decreasing_line_color="#e5383b"))
        lines = []
        if r is not None:
            lines = [(r.trigger, "触发价", "#f77f00", "dash"),
                     (r.stop, "止损", "#e5383b", "dash"), (r.target, "目标", "#2a9d8f", "dash")]
        for y, name, col, dash in lines:
            if y:
                fig.add_hline(y=y, line=dict(color=col, dash=dash, width=1.5),
                              annotation_text=f"{name} {fmt_price(y)}", annotation_position="right",
                              annotation_font_color=col)
        fig.update_layout(height=460, margin=dict(l=10, r=110, t=30, b=10), xaxis_rangeslider_visible=False,
                          title=f"{pick} 盘中 5 分钟 K 线" + (f" · {STATUS_ICON[r.status]}" if r else ""))
        st.plotly_chart(fig, width="stretch")

    panel()
