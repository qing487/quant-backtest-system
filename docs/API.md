# 回测引擎核心类设计（3.1）

本阶段只确定领域模型、职责边界和依赖方向，不实现完整撮合、滑点、绩效分析或事件循环。

## 类关系

```text
BacktestEngine
├── BacktestConfig        回测日期、初始资金、费率和交易单位
├── BaseStrategy          读取 StrategyContext，产生 Order
├── Portfolio             保存 cash 和 Position
├── list[Order]           订单生命周期记录
└── list[Trade]           模拟成交记录
```

数据流的职责边界：

```text
标准日线 -> StrategyContext -> BaseStrategy -> Order
                                             -> 模拟撮合（3.2）
                                             -> Trade
                                             -> Portfolio
```

## 核心类

| 类 | 模块 | 单一职责 |
| --- | --- | --- |
| `BacktestConfig` | `src.engine.engine` | 保存并校验一次回测的不可变参数 |
| `BacktestEngine` | `src.engine.engine` | 聚合配置、策略、账户、订单和成交，管理运行状态 |
| `Portfolio` | `src.engine.portfolio` | 管理现金、持仓集合和账户总权益 |
| `Position` | `src.engine.portfolio` | 表示单只股票的数量、成本、市价和未实现盈亏 |
| `Order` | `src.engine.trade` | 表示策略提交的买卖意图及生命周期状态 |
| `Trade` | `src.engine.trade` | 表示不可变的实际成交结果 |
| `BaseStrategy` | `src.strategy.base` | 规定所有策略统一继承的抽象类型 |
| `StrategyContext` | `src.strategy.base` | 向策略提供当前日线时间、行情字段和账户状态 |

## 关键设计约束

- 策略只产生订单，不直接修改资金和持仓。
- 订单与成交分离，便于后续加入拒单、撤单、滑点和部分成交。
- `Trade` 为不可变对象，避免历史成交被意外修改。
- `BacktestConfig` 为不可变对象，保证同一次回测参数稳定。
- 基础阶段不支持融资、融券和负持仓。
- A 股买入交易单位默认设为 100 股，具体校验留给后续模拟撮合层。
- 行情数据沿用数据层的标准字段，如 `trade_date`、`open`、`high`、`low`、`close` 和 `volume`。

## 3.2 后续接口

下一步将在上述类之上定义行情输入、逐 K 线运行、订单提交、模拟成交、账户记账和回测结果输出接口。
