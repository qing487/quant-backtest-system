# 回测引擎设计文档

> 适用范围：`src/engine/`、`src/strategy/base.py`、`src/data/data_feed.py`
>
> 当前模型：A 股日线、单股票单账户、T 日收盘产生信号、T+1 日开盘成交

## 1. 设计目标

回测引擎负责按确定顺序推进历史行情、调用策略、模拟成交并更新账户。设计重点如下：

- 避免未来函数：策略读取完整的 T 日行情后，订单最早在 T+1 日执行；
- 职责分离：数据读取、策略判断、撮合、账户记账分别由独立组件负责；
- 结果可审计：订单、成交和每日权益均保留在引擎实例中；
- 规则可配置：手续费、滑点、印花税、最低佣金和涨跌停限制由配置注入；
- 易于测试：数据源、账户和券商均可显式注入，核心逻辑无需访问网络；
- 保持确定性：相同数据、参数和策略应产生相同结果。

引擎不负责行情下载、数据清洗、因子计算、参数寻优和报告排版。这些能力位于
`src/data/`、`src/factors/`、`src/backtest/` 和 `src/visualization/`。

## 2. 总体架构

```mermaid
classDiagram
    class BacktestConfig {
        +date start_date
        +date end_date
        +float initial_cash
        +float commission_rate
        +int lot_size
        +float slippage_rate
        +float stamp_duty_rate
        +float minimum_commission
        +bool enforce_price_limits
        +float price_limit_pct
    }

    class BacktestEngine {
        +BacktestConfig config
        +BaseStrategy strategy
        +Portfolio portfolio
        +DataFeed data_feed
        +Broker broker
        +EngineState state
        +List~Order~ orders
        +List~Trade~ trades
        +List~float~ equity_curve
        +set_data_feed(data_feed)
        +set_broker(broker)
        +run()
    }

    class DataFeed {
        +Path db_path
        +List~Bar~ bars
        +load_stock_data(symbol, start, end, adjust_type) DataFeed
        +next() Bar
        +reset()
    }

    class Bar {
        +str stock_code
        +date trade_date
        +float open
        +float high
        +float low
        +float close
        +float volume
    }

    class BaseStrategy {
        <<abstract>>
        +initialize()
        +on_bar(context) Order
    }

    class StrategyContext {
        +date current_time
        +Bar bar
        +Portfolio portfolio
    }

    class Broker {
        +Portfolio portfolio
        +execute_order(order, execution_bar) Trade
    }

    class Portfolio {
        +float initial_cash
        +float cash
        +Dict positions
        +float market_value
        +float total_equity
        +get_position(symbol) Position
        +update_market_price(symbol, price)
        +apply_trade(trade)
    }

    class Position {
        +str symbol
        +int quantity
        +float average_cost
        +float market_price
        +float market_value
        +float unrealized_pnl
    }

    class Order {
        +str symbol
        +OrderSide side
        +int quantity
        +OrderType order_type
        +float limit_price
        +OrderStatus status
    }

    class Trade {
        +str order_id
        +str symbol
        +OrderSide side
        +int quantity
        +float price
        +float commission
        +float stamp_duty
        +datetime traded_at
    }

    BacktestEngine *-- BacktestConfig
    BacktestEngine o-- DataFeed
    BacktestEngine o-- Broker
    BacktestEngine o-- Portfolio
    BacktestEngine o-- BaseStrategy
    DataFeed *-- Bar
    BaseStrategy ..> StrategyContext
    StrategyContext --> Bar
    StrategyContext --> Portfolio
    BaseStrategy ..> Order
    Broker --> Order
    Broker --> Trade
    Broker --> Portfolio
    Portfolio *-- Position
    Portfolio --> Trade
```

### 2.1 组件职责

| 组件 | 核心职责 | 不负责 |
| --- | --- | --- |
| `DataFeed` | 从 SQLite 加载并按日期输出标准 `Bar` | 产生信号、撮合、记账 |
| `BaseStrategy` | 根据 `StrategyContext` 产生零或一个 `Order` | 决定成交价格、修改账户 |
| `BacktestEngine` | 编排生命周期和调用顺序，保存结果 | 实现具体策略或交易费用规则 |
| `Broker` | 校验订单、计算成交价与费用、生成 `Trade` | 产生策略信号、维护行情游标 |
| `Portfolio` | 维护现金与持仓，按成交记账并计算权益 | 判断订单是否应成交 |
| `Order` | 描述交易意图及订单状态 | 表示实际成交 |
| `Trade` | 保存不可变的成交事实 | 表示未成交委托 |

## 3. 核心执行流程

每根日线的处理顺序是系统最重要的时序约束：

```mermaid
sequenceDiagram
    participant Feed as DataFeed
    participant Engine as BacktestEngine
    participant Broker
    participant Portfolio
    participant Strategy as BaseStrategy

    Engine->>Strategy: initialize()
    loop 每个交易日
        Engine->>Feed: next()
        Feed-->>Engine: 当日 Bar
        Engine->>Broker: execute_order(昨日订单, 当日 Bar)
        Broker->>Portfolio: apply_trade(Trade)
        Broker-->>Engine: Trade 或 None
        Engine->>Portfolio: update_market_price(close)
        Engine->>Engine: 记录收盘权益
        Engine->>Strategy: on_bar(StrategyContext)
        Strategy-->>Engine: 明日待执行 Order 或 None
    end
    Engine->>Engine: 取消最后一日未执行订单
```

具体步骤：

1. `run()` 校验数据源、运行状态和共享账户关系；
2. 若未注入 `Broker`，根据 `BacktestConfig` 自动创建；
3. 重置 `DataFeed`，调用一次 `strategy.initialize()`；
4. 读取当日 `Bar`，先执行上一交易日留下的待处理订单；
5. 成交成功时，`Broker` 生成 `Trade`，并调用 `Portfolio.apply_trade()`；
6. 使用当日收盘价更新持仓市值，记录 `equity_curve` 和带日期的 `equity_history`；
7. 创建 `StrategyContext` 并调用 `strategy.on_bar()`；
8. 新订单进入待处理队列，等待下一根 Bar；
9. 数据结束后将仍待执行的订单标记为 `CANCELLED`。

因此策略无法用刚看到的 T 日收盘价在 T 日成交。这一约定是防止未来函数的基础。

## 4. 核心接口

### 4.1 引擎配置

```python
BacktestConfig(
    start_date: date,
    end_date: date,
    initial_cash: float = 1_000_000.0,
    commission_rate: float = 0.0003,
    lot_size: int = 100,
    slippage_rate: float = 0.0,
    stamp_duty_rate: float = 0.0,
    minimum_commission: float = 0.0,
    enforce_price_limits: bool = False,
    price_limit_pct: float = 0.10,
)
```

`BacktestConfig` 是不可变对象，在构造时校验日期、资金、费率和交易单位。配置一旦进入
引擎便不应在运行中改变，以保证结果可复现。

### 4.2 策略接口

```python
class BaseStrategy(ABC):
    def initialize(self) -> None: ...

    @abstractmethod
    def on_bar(self, context: StrategyContext) -> Order | None: ...
```

`StrategyContext` 只传递当前日期、当前 `Bar` 和账户状态。策略应返回订单或 `None`，
不得直接修改现金和持仓。当前接口每根 Bar 最多返回一个订单。

最小实现示例：

```python
class ExampleStrategy(BaseStrategy):
    def on_bar(self, context: StrategyContext) -> Order | None:
        if context.bar.close > context.bar.open:
            return Order(
                symbol=context.bar.stock_code,
                side=OrderSide.BUY,
                quantity=100,
            )
        return None
```

### 4.3 数据源接口

```python
feed = DataFeed(db_path).load_stock_data(
    stock_code="600519",
    start_date=date(2024, 1, 1),
    end_date=date(2024, 12, 31),
    adjust_type="qfq",
)

bar = feed.next()  # 数据结束时返回 None
feed.reset()
```

`DataFeed` 在加载时完成日期排序和 `Bar` 构造。空查询、非法股票代码、无效日期范围或
不支持的复权类型会直接失败，不把无效输入留到引擎主循环中处理。

### 4.4 撮合接口

```python
trade = broker.execute_order(order, execution_bar)
```

成交规则：

- 市价单按 T+1 开盘价并叠加方向相关滑点；
- 限价单只判断 T+1 开盘价是否满足限价，不模拟盘中触价；
- 买入数量必须符合 `lot_size`，卖出允许按实际持仓数量执行；
- 买入收取佣金，卖出收取佣金和印花税；
- 可选检查一字涨跌停；
- 资金不足、持仓不足或规则不满足时返回 `None`，订单标记为 `REJECTED`。

### 4.5 账户接口

`Portfolio` 是资金和持仓的唯一事实来源。`Broker` 与引擎必须持有同一个
`Portfolio` 实例，否则引擎拒绝运行配置。

主要不变量：

- 基础框架不允许负现金和负持仓；
- `total_equity = cash + market_value`；
- 买入平均成本包含交易费用；
- 清仓后删除对应 `Position`；
- `Trade` 为不可变对象，记账后不会被回写修改。

## 5. 状态模型

### 5.1 引擎状态

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> RUNNING: run()
    RUNNING --> FINISHED: 数据正常耗尽
    RUNNING --> FAILED: 未捕获异常
    FINISHED --> [*]
    FAILED --> [*]
```

每个 `BacktestEngine` 实例只能运行一次。需要重复回测时应创建新实例，以免订单、成交或
策略内部状态污染下一次结果。

### 5.2 订单状态

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> SUBMITTED: 下一根 Bar 到达
    SUBMITTED --> FILLED: 校验通过并完成记账
    SUBMITTED --> REJECTED: 资金、持仓或交易规则不满足
    CREATED --> CANCELLED: 回测结束且无下一根 Bar
```

## 6. 错误处理与结果记录

- 配置错误、缺少数据源、空数据源和重复运行使用 `ValueError` 立即失败；
- 引擎主循环发生异常时将状态改为 `FAILED`，随后原样抛出异常；
- 正常拒单不是系统异常，以 `OrderStatus.REJECTED` 表示；
- 引擎保存所有策略订单到 `orders`，保存成功成交到 `trades`；
- `equity_curve` 保存权益数值，`equity_history` 保存 `(trade_date, equity)`；
- 最后一日产生但没有执行机会的订单保留在 `orders` 中并标记为 `CANCELLED`。

批量回测入口在单只股票失败时可记录失败代码并继续其他股票，但这一容错属于
`src/backtest/` 的任务编排职责，不属于引擎核心。

## 7. 设计思路与取舍

### 7.1 组合优于继承

`BacktestEngine` 组合 `DataFeed`、`BaseStrategy`、`Broker` 和 `Portfolio`。除策略采用抽象
基类外，其他组件通过明确接口协作，便于分别测试和替换。

### 7.2 订单意图与成交事实分离

`Order` 可被拒绝或取消，而 `Trade` 只在真实模拟成交后创建。两者分离后，报告可以同时
解释“策略想做什么”和“账户实际发生了什么”。

### 7.3 账户记账集中化

只有 `Portfolio.apply_trade()` 修改现金与持仓。策略不能直接改账户，`Broker` 也不重复
实现记账公式，从而减少不同策略之间的资金计算偏差。

### 7.4 日线模型优先

当前只模拟日线开盘成交，不尝试用 OHLC 猜测盘中路径。该取舍牺牲了分钟级精度，但规则
清晰、可验证，适合当前 A 股日线数据集。

## 8. 扩展方式

| 需求 | 推荐扩展位置 |
| --- | --- |
| 新交易策略 | 继承 `BaseStrategy`，实现 `initialize()` 和 `on_bar()` |
| 新费用或成交规则 | 扩展/替换 `Broker`，通过 `set_broker()` 注入 |
| 新账户约束 | 在 `Portfolio.apply_trade()` 及其私有记账方法中实现 |
| 新行情来源 | 转换为标准 `Bar` 序列，保持 `DataFeed` 的 `next/reset` 语义 |
| 新回测指标 | 消费 `equity_history` 和 `trades`，不要侵入主循环 |
| HTML/图表报告 | 使用 `src/backtest/reporting.py` 和 `src/visualization/` |

扩展组件时必须保留三个关键约束：Broker 与引擎共享同一账户、策略不直接记账、T 日信号
不得在同一根 Bar 上成交。

## 9. 当前边界

- 一个引擎实例对应一个按时间推进的 `DataFeed`，批量入口通过“每只股票一个引擎”运行；
- 不支持同一 Bar 返回多笔订单；
- 不支持部分成交、撤单请求、停牌队列延续和订单跨日有效期；
- 不支持融资融券、卖空、期货保证金、现金利息和分红事件；
- 限价单只检查下一交易日开盘价；
- 涨跌停判断依赖行情中的 `pct_change`，且仅覆盖开盘价等于最高价和最低价的锁死情形；
- 基础权益曲线按每根 Bar 收盘后的账户状态记录。

这些边界应在引入组合级事件引擎或分钟级撮合前保持显式，避免调用方误解回测精度。

## 10. 相关文件

| 文件 | 说明 |
| --- | --- |
| `src/engine/engine.py` | 引擎配置、状态和主循环 |
| `src/engine/broker.py` | 订单校验、成交价、费用和成交生成 |
| `src/engine/portfolio.py` | 现金、持仓、估值和成交记账 |
| `src/engine/trade.py` | 订单与成交领域模型 |
| `src/data/data_feed.py` | SQLite 行情读取和 Bar 迭代 |
| `src/strategy/base.py` | 策略抽象接口和策略上下文 |
| `docs/API.md` | 字段与方法级 API 说明 |
| `tests/test_engine.py` | 引擎状态、依赖注入和生命周期测试 |
| `tests/test_backtest_integration.py` | T+1 成交的端到端测试 |
