# 短线右侧波段交易系统 (swing_trader)

一套完整的**右侧（趋势确认后）短线波段**交易程序：选股信号 → 仓位计算 → 止损/止盈管理 → 组合回测 → 每日扫描与持仓体检。
默认参数按 **A 股规则**（T+1、100 股一手、涨跌停、佣金 + 印花税）设计，所有参数都可以用一个 JSON 文件改成适合你自己的。

> ⚠️ 本程序是交易辅助和研究工具，不构成投资建议。任何参数在实盘前都应先用你自己关注的股票做历史回测，并小资金验证。

## 最简单的用法（Windows，不需要 PyCharm）

1. 下载本分支的 ZIP 并解压。
2. 双击 **`双击启动-图形界面.bat`**：第一次会自动安装（2–5 分钟），之后自动在浏览器打开界面。
3. 每天收盘后双击 **`双击运行-每日扫描.bat`**，查看明日买点。

> 电脑上需要有 Python（没有的话脚本会自动打开下载页，安装时勾选 "Add python.exe to PATH"）。

## 实时监控（自动计算买入点）

界面左侧选「📡 实时监控」：自选股列表每 15–300 秒自动刷新，用最新价格实时计算每只的状态：

| 状态 | 含义 |
|---|---|
| 🟢 已触发 | 以现价收盘就满足全部买入条件 |
| 🟡 接近 / ⚪ 等待突破 | 只差价格：**收盘站上「触发价」就出信号** |
| 🟣 等待放量 | 价格条件基本具备，量能不足 |
| 🔵 等待回踩 | 趋势向上，但还没回踩到均线 |
| 🟠 涨过头 | 离均线太远，不追 |
| ⛔ 趋势不符 | 不是右侧做多时机 |

每只都给出**触发价、追高上限、止损价、目标价、建议数量**，新触发时弹出提醒，并可查看盘中 5 分钟 K 线和触发价/止损线。

- 系统规则基于日线收盘，盘中显示的是「如果今天以现价收盘」的预判；回测验证过的做法是收盘确认、次日开盘买。
- 触发价是在现价附近搜索、用和回测完全相同的算法反推出来的（有测试保证两者一致）。
- 美股报价接近实时，加股约延迟 15 分钟，加密货币 7×24 实时；A 股暂不支持。

![实时监控](docs/live.png)

## 图形界面（推荐）

K 线图上直接标出买入信号和系统历史买卖点；输入买入价、止损价、止盈价，自动计算**盈亏比、打平所需胜率、基于历史的估算胜率和期望值**，并给出建议数量和结论。

```bash
pip install -r requirements.txt
streamlit run app.py          # 或在 PyCharm 里右键 run_app.py → Run
```

![界面截图](docs/screenshot.png)

- **估算胜率**：把你的止损/止盈换算成 ATR 倍数，在这只标的历史上的买入信号日（样本不足 20 个时用全部交易日）模拟同样的交易，统计最终赚钱的比例、触及止盈/止损的比例和平均 R。已扣手续费滑点；同一根 K 线同时碰到止损止盈按止损算。
- **结论**以期望值为准：期望 > 0 表示长期按这个设置做是赚钱的。
- 历史统计不代表未来，样本越少越不可靠。

## 〇、我的定制版（personal）

根据你的情况设定：**美股 / 加股 / 加密货币，资金 10 万以内，回撤 ≤ 10%，持有 3–10 天，只做回踩转强。**

| 项目 | 设定 | 原因 |
|---|---|---|
| 买点 | 只做「回踩 MA20 后转强」，关闭放量突破 | 你的偏好；买得低、止损近 |
| 每笔风险 | 账户 0.5% | 连亏 10 笔约回撤 5%，留出 10% 底线的余量 |
| 持仓 | 最多 3 只，单只 ≤ 33% | 小资金集中，但不重仓单票 |
| 止损 | 前低 / 1.8ATR，至少 1ATR | 回踩买点的自然止损位 |
| 止盈 | 1.5R 卖一半，剩余 2.5ATR 吊灯止损 | 3–10 天的波段，先落袋一部分 |
| 离场 | 收盘跌破 MA10 次日卖；5 天没到 0.5R 卖；最多 10 天 | 匹配 3–10 天的持有周期 |
| 回撤熔断 | 回撤 5% 每笔风险减半；回撤 8% 暂停开仓 10 天 | 守住 10% 回撤底线 |

### 真实数据回测（2019-06 至 2026-12，yfinance 日线，费用滑点已计入）

| 市场 | 标的 | 时间段 | 年化收益 | 最大回撤 | 夏普 | 交易数 | 胜率 | 平均R |
|---|---|---|---|---|---|---|---|---|
| 美股 `profiles/us.json` | 48 只大盘股/ETF，SPY 过滤 | 2019–2022 | 3.7% | -4.3% | 0.80 | 229 | 45% | 0.11 |
| | | 2023–至今 | 2.9% | -6.5% | 0.62 | 251 | 43% | 0.08 |
| 加密 `profiles/crypto.json` | 18 个主流币，BTC 过滤 | 2019–2022 | 11.1% | -6.1% | 1.48 | 123 | 43% | 0.46 |
| | | 2023–至今 | 5.9% | -7.2% | 0.88 | 151 | 40% | 0.27 |
| 加股 `profiles/ca.json` | 35 只 TSX 大盘股，XIU 过滤 | 2019–2022 | -0.2% | -5.4% | -0.04 | 208 | 41% | 0.00 |
| | | 2023–至今 | -2.1% | -10.1% | -0.67 | 242 | 41% | -0.08 |

结论与注意：
- **回撤目标达成**：美股和加密的最大回撤都在 7.5% 以内。代价是收益不高——每笔只冒 0.5–0.75% 的风险、最多 3 只。
- **加密货币表现最好**，趋势性强，回踩买点有效。
- **加股没有优势**：TSX 大盘股（银行、能源、公用事业）趋势性弱，建议只做模拟盘。
- **大盘过滤非常重要**：美股去掉 SPY 过滤后收益降到 0 附近。
- 调参时只改了在**两个时间段都变好**的参数（取消部分止盈、加密风险 0.75%），避免过度拟合。
- 回测有**幸存者偏差**（标的是今天仍然存在的大公司/主流币），实盘结果通常比回测差。先用小资金或模拟盘跑 1–2 个月，确认执行和回测一致再加仓。

市场规则（`--market`）：

| 市场 | T+1 | 涨跌停 | 最小单位 | 费用 | 其他 |
|---|---|---|---|---|---|
| `us` 美股 | 否 | 无 | 1 股 | 零佣金，滑点 0.1% | 过滤 $5 以下、日均成交额 < $2000 万 |
| `ca` 加股 TSX | 否 | 无 | 1 股 | 零佣金，滑点 0.15% | 过滤 $2 以下、日均成交额 < $200 万 |
| `crypto` 加密货币 | 否 | 无 | 0.000001 | 0.1% 手续费，滑点 0.15% | 365 天/年，单币 ≤ 25%（personal 为 33%） |

> 美股、加股、加密货币建议**分账户、分目录**管理，各自用自己的 `--equity`。

```bash
pip install yfinance

# 下载数据（yfinance 代码：美股 AAPL，加股 SHOP.TO，加密 BTC-USD）
python -m swing_trader fetch --symbols NVDA,AAPL,MSFT,AMZN,META,TSLA,AMD,AVGO --out data_us
python -m swing_trader fetch --symbols SPY --out idx           # 美股大盘过滤
python -m swing_trader fetch --symbols SHOP.TO,RY.TO,TD.TO,CNQ.TO,ENB.TO,CP.TO --out data_ca
python -m swing_trader fetch --symbols XIU.TO --out idx         # 加股大盘过滤
python -m swing_trader fetch --symbols BTC-USD,ETH-USD,SOL-USD,BNB-USD,XRP-USD --out data_crypto

# 回测
python -m swing_trader backtest --config profiles/us.json --data data_us --index idx/SPY.csv
python -m swing_trader backtest --config profiles/ca.json --data data_ca --index idx/XIU.TO.csv
python -m swing_trader backtest --config profiles/crypto.json --data data_crypto --index data_crypto/BTC-USD.csv

# 每日扫描（--peak 填账户历史最高权益，启用回撤熔断提示）
python -m swing_trader scan --config profiles/us.json --data data_us --index idx/SPY.csv --equity 50000 --peak 52000
```

## 一、交易逻辑（通用框架）

**只做右侧**：不抄底、不猜顶，等趋势确认后再入场，用止损控制错误的代价。

| 环节 | 规则（默认值） |
|---|---|
| 大盘过滤 | 指数收盘在 20 日均线上方才开新仓（提供指数数据时） |
| 趋势过滤 | 收盘 > MA20 > MA60，MA20 向上，MACD 柱 > 0 |
| 形态 A：放量突破 | 收盘突破前 20 日最高价，量比 ≥ 1.5，收在当日振幅上部 60% |
| 形态 B：回踩转强 | 近 5 日回踩到 MA20 附近，今日收盘站上昨日高点和 MA10 |
| 防追高 | 收盘离 MA20 超过 3 个 ATR 不买；次日高开超过 3% 不追；一字涨停不买 |
| 初始止损 | 入场价 − 2ATR 与 前 10 日低点 取更近者，且至少 1ATR |
| 仓位 | 固定风险：止损打掉只亏账户 1%；单票不超过 30%；最多 4 只 |
| 保本 | 浮盈达到 1R 后，止损上移到成本价 |
| 部分止盈 | 到达 2R 卖出一半 |
| 移动止损 | 吊灯止损：持仓以来最高价 − 3ATR，止损只上移不下移 |
| 趋势离场 | 收盘跌破 MA20，次日开盘卖出 |
| 时间止损 | 持有 8 天仍未达到 0.5R 就离场；最长持有 30 天 |

> R = 每股风险 = 买入价 − 初始止损价。用 R 衡量盈亏，可以让不同价格的股票在同一把尺子下比较。

## 二、快速开始

```bash
pip install -r requirements.txt

# 1) 用模拟数据跑一遍，熟悉输出（模拟数据结果无参考意义）
python -m swing_trader demo

# 2) 下载真实数据（需要 pip install akshare），每只股票一个 CSV
python -m swing_trader fetch --symbols 600519,000858,300750,601318 --start 20200101 --out data

# 3) 历史回测（可选 --index 指数 CSV 做大盘过滤；--out 保存交易明细）
python -m swing_trader backtest --data data --index index.csv --start 2021-01-01 --out results

# 4) 每天收盘后扫描明日买点
python -m swing_trader scan --data data --equity 100000 --cash 60000

# 5) 持仓体检：重算移动止损、提示该不该卖
python -m swing_trader positions --data data --positions positions.json
```

CSV 支持英文列名 `date,open,high,low,close,volume[,amount]`，也支持中文列名 `日期,开盘,最高,最低,收盘,成交量[,成交额]`（通达信 / 同花顺 / akshare 导出的格式都可以）。**请使用前复权数据。**

持仓文件格式见 `positions.example.json`。

## 三、量身定制

```bash
# 导出完整参数，按自己的情况修改
python -m swing_trader config --preset balanced > my_config.json
python -m swing_trader backtest --data data --config my_config.json
```

预设风格（`personal` 见第〇节）：

| 预设 | 每笔风险 | 最多持仓 | 特点 |
|---|---|---|---|
| `conservative` 稳健 | 0.5% | 3 | 量能要求更高、止损更紧、1.5R 先止盈 |
| `balanced` 均衡（默认） | 1% | 4 | 见上表 |
| `aggressive` 进取 | 2% | 5 | 止损更宽、3R 才止盈、让利润奔跑 |

最值得根据自己情况调整的参数：

- `initial_capital`、`risk_per_trade`、`max_positions`：资金量和能承受的回撤。经验上：**最大回撤 ≈ 每笔风险 × 最大连续亏损次数**。
- `enable_breakout` / `enable_pullback`：只做突破，还是只做回踩，或者都做。
- `breakout_volume_ratio`：对放量的要求，越高信号越少越精。
- `stop_atr_mult`、`trail_atr_mult`：止损宽窄，股性越活跃越要放宽。
- `take_profit_r`、`take_profit_pct`：止盈的早晚和比例。
- `time_stop_days`、`max_hold_days`：你的"短线"是 3 天还是 3 周。
- `exit_ma`：收盘跌破哪条均线离场（`ma_fast`/`ma_mid`/`none`）；`pullback_ma`：回踩哪条均线算买点。
- `dd_reduce_at` / `dd_halt_at`：回撤熔断线。
- 市场规则用 `--market cn/us/ca/crypto` 或配置文件里的 `"market"` 切换。

建议流程：先选一个预设 → 用自己常看的 20～50 只股票回测 → 看「按形态统计」和「按离场原因统计」找出拖后腿的环节 → 一次只改一个参数 → 用不同时间段验证，避免过度拟合。

## 四、每日操作流程

1. 收盘后更新数据，运行 `scan` 得到候选和止损价、股数。
2. 运行 `positions` 检查持仓，按提示调整止损单或次日卖出。
3. 次日开盘：高于「放弃追高价」不追；买入后**立刻**设置止损条件单。
4. 每周复盘：记录每笔交易的 R 倍数，看系统是否按预期在运行。

## 五、回测引擎说明

- 收盘出信号、**次日开盘**成交，不使用未来数据（有测试保证）。
- T+1：买入当天不触发卖出；一字涨停买不进，一字跌停卖不出。
- 跳空低开跌破止损时按开盘价成交（真实反映跳空损失）。
- 计入佣金（最低 5 元）、卖出印花税和滑点。
- 回测结束时仍持有的仓位按最后收盘价平仓统计。

## 六、目录结构

```
swing_trader/
  config.py      参数与预设
  indicators.py  技术指标（MA、ATR、MACD、量比…）
  strategy.py    入场信号、止损与离场规则
  risk.py        仓位计算、交易费用
  backtest.py    组合回测引擎
  metrics.py     绩效统计
  scanner.py     每日扫描、持仓体检
  data.py        数据读取 / 下载 / 模拟数据
  cli.py         命令行
tests/           单元测试 (python -m pytest)
```
