# A 股行情数据获取

项目通过 AKShare 获取 A 股日线行情，默认时间范围为 `2015-01-01` 至上海时区的当前日期。

每只股票会获取并分别保存三套数据：

| 文件名标记 | AKShare `adjust` | 含义 |
| --- | --- | --- |
| `_none_` | `""` | 不复权 |
| `_qfq_` | `qfq` | 前复权 |
| `_hfq_` | `hfq` | 后复权 |

## 安装依赖

```bash
python -m pip install -r requirements.txt
```

## 获取指定股票

```bash
python -m src.data.data_fetcher 000001 600519
```

也可以自定义日期或输出目录：

```bash
python -m src.data.data_fetcher 000001 600519 \
  --start-date 2015-01-01 \
  --end-date 2026-07-30 \
  --output-dir data/raw
```

## 获取全 A 股

省略股票代码时，程序先通过 `stock_zh_a_spot_em` 获取当前 A 股代码列表，再逐只下载：

```bash
python -m src.data.data_fetcher
```

全市场抓取耗时较长。单只股票失败会记录日志并继续，其余股票不受影响；只要存在失败，命令最终返回非零退出码。

## Python API

```python
from src.data.data_fetcher import fetch_all_adjustments

results = fetch_all_adjustments("000001")
```

输出 CSV 统一包含以下列：`trade_date`、`stock_code`、`open`、`high`、`low`、`close`、`volume`、`amount`、`amplitude`、`pct_change`、`change`、`turnover_rate`、`adjust_type`。
