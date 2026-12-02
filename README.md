# 短线右侧波段交易系统 (swing_trader)

一套完整的**右侧（趋势确认后）短线波段**交易程序：选股信号 → 仓位计算 → 止损/止盈管理 → 组合回测 → 每日扫描与持仓体检。
默认参数按 **A 股规则**（T+1、100 股一手、涨跌停、佣金 + 印花税）设计，所有参数都可以用一个 JSON 文件改成适合你自己的。

> ⚠️ 本程序是交易辅助和研究工具，不构成投资建议。任何参数在实盘前都应先用你自己关注的股票做历史回测，并小资金验证。

## 一、交易逻辑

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

三种预设风格：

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
- 如果做港股/美股：`t_plus_one: false`，`price_limit: 0`，`stamp_tax`/`lot_size` 按市场改。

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
