# 基本面因子说明

`src/factors/factor_library.py` 从 AKShare 财务指标接口和东方财富历史估值接口
读取单只股票的数据，并返回统一字段的 `pandas.DataFrame`。数据按
`report_date` 倒序，因此第一行就是最新报告期。

| 字段 | 含义 | 单位/解释 |
| --- | --- | --- |
| `pe` | 市盈率 | 报告期当日或之前最近交易日的 PE(TTM)，缺失时使用静态 PE |
| `pb` | 市净率 | 报告期当日或之前最近交易日的市净率 |
| `roe` | 净资产收益率 | 净利润 / 净资产，按接口返回的百分比数值保存 |
| `profit_growth` | 净利润同比增长率 | 本期净利润相对上期的同比变化，百分比数值 |
| `gross_margin` | 销售毛利率 | `(营业收入 - 营业成本) / 营业收入`，百分比数值 |

AKShare 当前版本的 Sina 财务指标接口可能令“销售毛利率”为空；此时使用
`100 - 主营业务成本率` 计算。历史估值接口目前对部分股票只覆盖 2018 年以后，
更早报告期的 PE/PB 会保留为缺失值，避免用未来数据回填。

## 数据库

`src/data/schema.sql` 会创建 `factor_values` 表，主键为
`(stock_code, report_date)`。报表中的缺失值以 `NULL` 保存，不把 `0` 当作缺失。

示例查询：

```sql
SELECT stock_code, report_date, pe, pb, roe, profit_growth, gross_margin
FROM factor_values
WHERE stock_code = '600519'
ORDER BY report_date DESC
LIMIT 5;
```

抓取接口只负责返回 DataFrame；入库时应按 `(stock_code, report_date)` 做 upsert，
这样重复运行更新任务不会产生重复记录。

### DataFrame 查询接口

`query_factor_values()` 直接从 SQLite 的 `factor_values` 表读取数据，不会请求
AKShare。结果按股票代码和报告期升序排列，股票代码保留为字符串，报告期转换为
`pandas.Timestamp`：

```python
from datetime import date

from src.factors import query_factor_values

factors = query_factor_values(
    stock_codes=["600519", "000001"],
    start_date=date(2020, 1, 1),
    end_date=date(2026, 8, 18),
    factors=["pe", "pb", "roe"],
)
```

省略 `stock_codes`、日期或 `factors` 时，分别表示不限制股票、不限制报告期、
返回全部基本面因子。查询没有记录时仍返回包含所选字段的空 DataFrame。

## 批量入库

批量加载器从 `config/backtest_universe.txt` 读取回测股票代码，不扫描全市场。
默认跳过已经有因子记录的股票，因此可以中断后直接重跑：

```bash
# 先验证两只股票，间隔 1 秒
python -m src.factors.batch_loader --limit 2 --delay 1

# 处理回测股票池；失败或无数据代码会在日志末尾列出，下次重跑会继续
python -m src.factors.batch_loader --delay 1

# 使用另一份回测股票池
python -m src.factors.batch_loader --universe-file config/my_universe.txt --delay 1

# 只刷新指定股票
python -m src.factors.batch_loader --stock-code 600519 --force
```

每只股票会请求财务指标和历史估值接口，执行时间取决于数据源响应速度；建议先用
`--limit` 验证，再逐步扩大范围。`--force` 会重新请求已有股票，日常断点续跑不需要它。

## 布林带策略调优

布林带策略使用沪深 300 快照股票池和 2015-01-01 至 2026-08-18 的行情，对
`window=(10, 20, 30)`、`num_std=(1.5, 2.0, 2.5)` 做网格回测。样本内综合表现
最好的组合为 `window=30`、`num_std=2.5`，已作为策略默认参数。

完整结果保存在 `data/reports/bollinger_tuning_csi300_20260818.csv`。该参数来自
同一历史区间的样本内选择，不能替代样本外验证或滚动窗口验证。

## 技术面因子

`src/factors/technical.py` 根据 `daily_price` 的 OHLCV 行情计算八类技术面因子：

- 动量：20/60日收益率。
- 趋势：收盘价相对20日均线偏离、短中长期均线和指数均线。
- RSI：14日相对强弱指标。
- MACD：12/26日指数平滑异同移动平均线及信号线、柱体。
- 布林带：20日 `%B` 和带宽。
- ATR：20日平均真实波幅及其占价格比例。
- 波动率：20日收益率滚动标准差。
- 成交量：OBV 和20日成交量比率。

通过 `compute_technical_factors()` 统一计算。因子使用当日收盘数据，实际交易信号应在回测中错开到下一交易日成交。
