"""每日一键运行：在 PyCharm 里右键本文件 → Run 'run_daily'。

只需要修改下面「我的设置」部分。流程：
  1. 下载最新行情（yfinance）
  2. 扫描明日买点
  3. 检查持仓（如果 positions.json 存在）
把 MODE 改成 "backtest" 可以做历史回测。
"""

from pathlib import Path

from swing_trader.cli import main

# ===================== 我的设置 =====================
MARKET = "us"              # "us" 美股 / "crypto" 加密货币 / "ca" 加股
MODE = "daily"             # "daily" 每日扫描 / "backtest" 历史回测
EQUITY = 100000            # 当前账户总权益
PEAK = 100000              # 账户历史最高权益（用于回撤熔断提示）
UPDATE_DATA = True         # 是否先下载最新行情
START = "20190101"         # 下载数据的起始日期

SYMBOLS = {
    "us": "NVDA,AAPL,MSFT,AMZN,META,GOOGL,TSLA,AMD,AVGO,NFLX,PLTR,UBER,COST,JPM,LLY,QQQ",
    "crypto": "BTC-USD,ETH-USD,SOL-USD,XRP-USD,BNB-USD,DOGE-USD,LINK-USD,AVAX-USD,ADA-USD",
    "ca": "SHOP.TO,RY.TO,TD.TO,CNQ.TO,ENB.TO,CP.TO,CSU.TO,AEM.TO,BN.TO",
}
INDEX = {"us": "SPY", "crypto": "BTC-USD", "ca": "XIU.TO"}  # 大盘过滤用的指数
# ====================================================

ROOT = Path(__file__).resolve().parent
DATA = ROOT / f"data_{MARKET}"
IDX_DIR = ROOT / "idx"
CONFIG = ROOT / "profiles" / f"{MARKET}.json"
POSITIONS = ROOT / "positions.json"


def run():
    index_csv = IDX_DIR / f"{INDEX[MARKET]}.csv"
    if UPDATE_DATA:
        print(">>> 下载行情 ...")
        main(["fetch", "--symbols", SYMBOLS[MARKET], "--start", START, "--out", str(DATA)])
        main(["fetch", "--symbols", INDEX[MARKET], "--start", START, "--out", str(IDX_DIR)])

    if not index_csv.exists():
        index_csv = DATA / f"{INDEX[MARKET]}.csv"
    common = ["--config", str(CONFIG), "--data", str(DATA)]
    if index_csv.exists():
        common += ["--index", str(index_csv)]
    else:
        print(f"(没有找到指数数据 {INDEX[MARKET]}.csv，本次不做大盘过滤)")
    if MODE == "backtest":
        main(["backtest", *common, "--out", str(ROOT / "results" / MARKET)])
        return

    print("\n>>> 明日买点扫描")
    main(["scan", *common, "--equity", str(EQUITY), "--peak", str(PEAK)])

    if POSITIONS.exists():
        print("\n>>> 持仓检查")
        main(["positions", "--config", str(CONFIG), "--data", str(DATA),
              "--positions", str(POSITIONS)])
    else:
        print(f"\n(没有找到 {POSITIONS.name}，跳过持仓检查。格式参考 positions.example.json)")


if __name__ == "__main__":
    run()
