"""命令行入口。

  python -m swing_trader demo                         # 用模拟数据跑一遍回测，熟悉系统
  python -m swing_trader backtest --data data/        # 用你自己的 CSV 回测
  python -m swing_trader scan --data data/ --equity 100000
  python -m swing_trader positions --data data/ --positions positions.json
  python -m swing_trader fetch --source yfinance --symbols AAPL,NVDA,SPY --out data_us/
  python -m swing_trader config --market us --preset personal > my_us.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from .backtest import Backtester
from .config import MARKETS, PRESETS, load_config
from .data import fetch_akshare, fetch_yfinance, load_csv, load_dir, synthetic_market
from .metrics import format_report
from .scanner import load_positions, review_positions, scan

pd.set_option("display.unicode.east_asian_width", True)
pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 30)


def _common(p: argparse.ArgumentParser, need_data: bool = True):
    p.add_argument("--config", help="JSON 配置文件路径")
    p.add_argument("--preset", choices=list(PRESETS), help="风格预设")
    p.add_argument("--market", choices=list(MARKETS), help="市场：cn A股 / us 美股 / ca 加股 / crypto 加密货币")
    if need_data:
        p.add_argument("--data", required=True, help="CSV 行情目录（每只股票一个文件）")
        p.add_argument("--index", help="指数 CSV，用于大盘过滤（可选）")


def _print_backtest(res, out_dir: str | None):
    print("\n==== 回测绩效 ====")
    print(format_report(res.stats))
    if len(res.trades):
        print("\n==== 按形态统计 ====")
        g = res.trades.groupby("setup").agg(次数=("pnl", "size"), 胜率=("pnl", lambda x: (x > 0).mean()),
                                            平均R=("r_multiple", "mean"), 总盈亏=("pnl", "sum"))
        print(g.round(3).to_string())
        print("\n==== 按离场原因统计 ====")
        g = res.trades.groupby("exit_reason").agg(次数=("pnl", "size"), 平均R=("r_multiple", "mean"))
        print(g.round(3).to_string())
        print("\n==== 最近 10 笔交易 ====")
        print(res.trades.tail(10).round(3).to_string(index=False))
    if out_dir:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        res.trades.to_csv(out / "trades.csv", index=False, encoding="utf-8-sig")
        res.equity.to_csv(out / "equity.csv", encoding="utf-8-sig")
        (out / "stats.json").write_text(json.dumps(res.stats, ensure_ascii=False, indent=2,
                                                   default=float), encoding="utf-8")
        print(f"\n结果已保存到 {out}/ (trades.csv, equity.csv, stats.json)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="swing_trader", description="短线右侧波段交易系统")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("demo", help="用模拟数据回测演示")
    _common(p, need_data=False)
    p.add_argument("--out", help="保存结果目录")

    p = sub.add_parser("backtest", help="历史回测")
    _common(p)
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--out", help="保存结果目录")

    p = sub.add_parser("scan", help="收盘后扫描明日买入信号")
    _common(p)
    p.add_argument("--equity", type=float, required=True, help="账户总权益")
    p.add_argument("--cash", type=float, help="可用资金（默认等于总权益）")
    p.add_argument("--peak", type=float, help="账户历史最高权益，用于回撤熔断提示")

    p = sub.add_parser("positions", help="持仓体检：移动止损与离场提示")
    _common(p)
    p.add_argument("--positions", required=True, help="持仓 JSON 文件")

    p = sub.add_parser("fetch", help="下载日线到 CSV（yfinance: 美股/加股/加密货币；akshare: A 股）")
    p.add_argument("--source", choices=["yfinance", "akshare"], default="yfinance")
    p.add_argument("--symbols", required=True, help="逗号分隔，如 AAPL,SHOP.TO,BTC-USD 或 600519")
    p.add_argument("--start", default="20200101")
    p.add_argument("--end", default=pd.Timestamp.today().strftime("%Y%m%d"))
    p.add_argument("--out", default="data")

    p = sub.add_parser("config", help="输出完整配置（可重定向成文件后修改）")
    _common(p, need_data=False)

    a = ap.parse_args(argv)

    if a.cmd == "fetch":
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        fetch = fetch_yfinance if a.source == "yfinance" else fetch_akshare
        for sym in [x.strip() for x in a.symbols.split(",") if x.strip()]:
            try:
                df = fetch(sym, a.start, a.end)
            except Exception as e:  # 单只失败不影响其他
                print(f"{sym}: 下载失败 ({e})")
                continue
            df.to_csv(out / f"{sym}.csv")
            print(f"{sym}: {len(df)} 条 -> {out / (sym + '.csv')}")
        return 0

    cfg = load_config(a.config, a.preset, a.market)

    if a.cmd == "config":
        print(json.dumps({"preset": a.preset or "balanced", **cfg.to_dict()}, ensure_ascii=False, indent=2))
        return 0

    if a.cmd == "demo":
        data, index_df = synthetic_market()
        print("使用模拟数据（20 只虚拟股票，约 3 年），仅用于演示流程，结果不代表真实收益。")
        _print_backtest(Backtester(data, cfg, index_df).run(), a.out)
        return 0

    data = load_dir(a.data)
    index_df = load_csv(a.index) if getattr(a, "index", None) else None

    if a.cmd == "backtest":
        _print_backtest(Backtester(data, cfg, index_df).run(a.start, a.end), a.out)
    elif a.cmd == "scan":
        if a.peak:
            dd = 1 - a.equity / a.peak
            if cfg.dd_halt_at and dd >= cfg.dd_halt_at:
                print(f"⚠ 账户回撤 {dd:.1%} 已超过熔断线 {cfg.dd_halt_at:.0%}：暂停开新仓 "
                      f"{cfg.dd_cooldown_bars} 个交易日，先复盘。")
            elif cfg.dd_reduce_at and dd >= cfg.dd_reduce_at:
                print(f"⚠ 账户回撤 {dd:.1%} 超过 {cfg.dd_reduce_at:.0%}：每笔风险已减为 "
                      f"{cfg.dd_reduce_factor:.0%}。")
        res = scan(data, cfg, a.equity, a.cash, index_df, a.peak)
        if res.empty:
            print("今日无符合条件的右侧信号。空仓也是一种仓位。")
        else:
            print(f"共 {len(res)} 个信号，最多持仓 {cfg.max_positions} 只，按评分从高到低选择：")
            print(res.to_string(index=False))
            print("\n执行纪律：次日开盘高于『放弃追高价』不追；买入后立即按止损价设置条件单。")
    elif a.cmd == "positions":
        print(review_positions(load_positions(a.positions), data, cfg).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
