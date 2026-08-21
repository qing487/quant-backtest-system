# 回测系统 API 文档

> 适用版本：Phase 1 / v0.1
> 适用范围：3.1 核心类设计、3.2 接口实现、3.3 策略信号验证

## 1. 文档说明

本文档定义回测系统各核心类的职责、属性、公开方法、参数、返回值和异常。接口状态分为：

- **已实现**：当前代码中已经存在，可直接调用；
- **待实现**：后续阶段需要按本文档补充的扩展接口。

| 模块 | 当前状态 |
| --- | --- |
| `BacktestConfig`、`BacktestEngine` 基础对象 | 已实现 |
| `BaseStrategy`、`StrategyContext` | 已实现 |
| `BuyAndHoldStrategy` 买入持有策略 | 已实现 |
| `DualMovingAverageStrategy` 双均线策略 | 已实现 |
| `MomentumStrategy` 动量策略 | 已实现 |
| `MeanReversionStrategy` 均值回归策略 | 已实现 |
| `Bar` 日线数据协议 | 已实现 |
| `Portfolio`、`Position` 基础属性和查询 | 已实现 |
| `Order`、`Trade` 领域对象 | 已实现 |
| `DataFeed` 数据读取接口 | 已实现 |
| `Broker` 模拟成交接口 | 已实现 |
| 引擎主循环、账户成交记账 | 已实现 |

## 2. 整体架构与数据流

```text
SQLite daily_price
        │
        ▼
    DataFeed ── Bar ──▶ StrategyContext ──▶ BaseStrategy
                                                   │
                                                   ▼
                                                 Order
                                                   │
                                                   ▼
BacktestEngine ────────────────────────────────▶ Broker
        │                                          │
        │                                          ▼
        │                                        Trade
        │                                          │
        └──────────────────────────────────────────▼
                                               Portfolio
```

`BacktestEngine` 负责控制调用顺序，各组件之间通过 `Bar`、`StrategyContext`、`Order` 和 `Trade` 传递数据。

| 组件 | 负责 | 不负责 |
| --- | --- | --- |
| `DataFeed` | 查询 SQLite、按日期升序输出标准日线 | 数据清洗、指标计算、策略判断 |
| `StrategyContext` | 封装当前时间、Bar 和只读账户状态 | 产生信号、执行交易、修改账户 |
| `BaseStrategy` | 读取上下文并产生 `Order` | 查询数据库、修改账户、计算手续费 |
| `Order` | 描述股票、方向、数量、类型和订单状态 | 决定成交结果、扣减资金、更新持仓 |
| `Broker` | 校验订单、模拟成交、生成 `Trade` | 产生策略信号、读取行情数据 |
| `Trade` | 记录订单实际成交的数量、价格、手续费和时间 | 模拟撮合、主动修改资金或持仓 |
| `Portfolio` | 保存现金和持仓、估值、根据成交记账 | 产生订单、决定成交价格 |
| `BacktestEngine` | 组装依赖、驱动主循环、保存订单和成交 | 实现具体策略、SQL 查询或撮合规则 |

## 3. Bar 数据协议

`Bar` 是一只股票在一个交易日的不可变日线行情对象，由 `DataFeed` 输出并传入 `StrategyContext`。其字段按 `daily_price` 表的市场行情字段定义，数据库生成的 `created_at` 是入库元数据，不属于 Bar。

### 3.1 类定义

**模块**：`src.data.data_feed`
**状态**：已实现

```python
from dataclasses import dataclass
from datetime import date
from typing import Optional


@dataclass(frozen=True)
class Bar:
    stock_code: str
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    amplitude: Optional[float]
    pct_change: Optional[float]
    change: Optional[float]
    turnover_rate: Optional[float]
    adjust_type: str
```

`trade_date` 使用 Python `date`，不使用字符串或 `datetime`。数据库中的 `TEXT` 日期由数据喂入层在边界处转换为 `date`。

### 3.2 字段说明

```python
{
    "stock_code": "600519",       # str，六位 A 股代码
    "trade_date": date(2024, 1, 2), # date，交易日期
    "open": 1680.00,              # float，单位：元
    "high": 1710.00,              # float，单位：元
    "low": 1675.00,               # float，单位：元
    "close": 1700.00,             # float，单位：元
    "volume": 32500.0,            # float，单位：手
    "amount": 5510000000.0,       # float，单位：元
    "adjust_type": "qfq",         # str：qfq / hfq / none
}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `stock_code` | `str` | 六位 A 股代码，保留前导零 |
| `trade_date` | `date` | 交易日期，不包含时分秒 |
| `open` / `high` / `low` / `close` | `float` | OHLC 价格，单位为元 |
| `volume` | `float` | 成交量，单位为手 |
| `amount` | `float` | 成交额，单位为元 |
| `amplitude` | `Optional[float]` | 振幅，可为空 |
| `pct_change` | `Optional[float]` | 涨跌幅，可为空 |
| `change` | `Optional[float]` | 涨跌额，可为空 |
| `turnover_rate` | `Optional[float]` | 换手率，可为空 |
| `adjust_type` | `str` | `qfq`、`hfq` 或 `none` |

`Bar` 创建时校验股票代码、日期、复权类型、OHLC 关系及非负成交量等数据库约束。策略通过 `StrategyContext.bar` 读取 Bar，字段命名与 `daily_price` 表保持一致，不使用 `date` 等别名。

## 4. 成交时点约定

系统统一采用 **“T 日收盘产生信号，T+1 日开盘成交”**，不允许使用产生信号的同一根 Bar 成交。这样可以避免策略读取 T 日收盘数据后，又假设自己能够以已经形成的 T 日收盘价成交所造成的未来函数问题。

### 4.1 执行顺序

1. 策略在 T 日收盘后收到完整的 T 日 `Bar`，其中包含当日 `close`；
2. `strategy.on_bar()` 根据 T 日 Bar 产生 `Order`；
3. 引擎保存该订单，但 T 日不执行；
4. T+1 日 Bar 到达后，`Broker` 先使用其 `open` 处理 T 日产生的订单；
5. 成交成功时生成 `Trade` 并更新 `Portfolio`；
6. T+1 日收盘后，策略再读取完整的 T+1 日 Bar 并产生下一批订单。

```text
T 日收盘 Bar → StrategyContext → Order
                                  │
                                  ▼
                         等待下一交易日
                                  │
                                  ▼
T+1 日 open → Broker → Trade → Portfolio
```

### 4.2 市价单和限价单

- 市价单：统一按 T+1 日 `open` 成交；
- 买入限价单：当 `T+1 open <= limit_price` 时按 T+1 日 `open` 成交；当开盘价高于限价时标记为 `REJECTED`；
- 卖出限价单：当 `T+1 open >= limit_price` 时按 T+1 日 `open` 成交；当开盘价低于限价时标记为 `REJECTED`；
- 资金不足、持仓不足或数量不符合交易单位时，同样标记为 `REJECTED`；
- 基础阶段不处理盘中价格触及限价的情况，只判断 T+1 日开盘价。

回测最后一个交易日产生的订单没有 T+1 Bar，不能成交。引擎结束回测时将其标记为 `CANCELLED`，且不生成 `Trade`。

### 4.3 测试约定

买入持有策略的集成测试必须至少提供两根 Bar：第一天收盘后产生买入订单，第二天按 `open` 成交。断言应覆盖订单状态、成交日期、成交价格、手续费、现金、持仓数量和最终权益。

## 5. DataFeed（数据喂入层）

**模块**：`src.data.data_feed`
**状态**：已实现

### 5.1 属性

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `db_path` | `Path` | SQLite 数据库文件路径 |
| `bars` | `List[Bar]` | 当前加载并按 `trade_date` 升序排列的 Bar 列表 |
| `index` | `int` | 下一根待输出 Bar 的位置 |
| `stock_code` | `Optional[str]` | 当前加载的股票代码 |
| `adjust_type` | `Optional[str]` | 当前数据的复权类型 |

### 5.2 构造方法

#### `DataFeed(db_path: Optional[Union[str, Path]] = None)`

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `db_path` | `Optional[Union[str, Path]]` | `None` | 为 `None` 时使用 `data/database/stock_data.db` |

**返回**：新建的 `DataFeed` 实例。
**异常**：数据库文件不存在时抛出 `FileNotFoundError`。

### 5.3 公开方法

#### `load_stock_data(stock_code: str, start_date: Optional[date] = None, end_date: Optional[date] = None, adjust_type: str = "qfq") -> DataFeed`

从 `daily_price` 加载指定股票和复权类型的数据，并将数据库行转换为 Bar 列表，迭代位置重置为 0。SQL 查询使用 `ORDER BY trade_date ASC`。

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `stock_code` | `str` | 无 | 六位股票代码，如 `"600519"` |
| `start_date` | `Optional[date]` | `None` | 可选开始日期，包含当天 |
| `end_date` | `Optional[date]` | `None` | 可选结束日期，包含当天 |
| `adjust_type` | `str` | `"qfq"` | `"qfq"`、`"hfq"` 或 `"none"` |

**返回**：`self`，支持链式调用。
**异常**：

- 股票代码不是六位数字时抛出 `ValueError`；
- 复权类型非法时抛出 `ValueError`；
- 开始日期晚于结束日期时抛出 `ValueError`；
- 查询结果为空时抛出 `ValueError`。

#### `next() -> Optional[Bar]`

返回下一根符合第 3 节协议的 Bar，同时将 `index` 加 1；数据遍历结束时返回 `None`。实现时应将数据库中的 `YYYY-MM-DD` 文本转换为 `date`。

#### `reset() -> None`

将 `index` 重置为 0，不重新查询数据库。

## 6. StrategyContext（策略上下文）

**模块**：`src.strategy.base`
**状态**：已实现

### 6.1 属性

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `current_time` | `date` | 当前 Bar 对应的交易日期 |
| `bar` | `Bar` | 当前不可变标准日线 |
| `portfolio` | `Portfolio` | 当前账户状态，供策略只读访问 |

### 6.2 构造方法

#### `StrategyContext(current_time: date, bar: Bar, portfolio: Portfolio)`

**返回**：不可变的策略上下文对象。策略不得通过上下文直接修改现金或持仓。

## 7. BaseStrategy（策略抽象基类）

**模块**：`src.strategy.base`
**状态**：已实现

### 7.1 属性

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `name` | `str` | 策略名称，默认使用具体策略类名 |

### 7.2 构造方法

#### `BaseStrategy(name: Optional[str] = None)`

抽象类不能直接用于回测，具体策略必须继承并实现 `on_bar()`。

### 7.3 公开方法

#### `initialize() -> None`

回测开始前由引擎调用一次。具体策略可以重写该方法，初始化计数器、窗口等内部状态。

#### `on_bar(context: StrategyContext) -> Optional[Order]`

每根 K 线到来时由引擎调用，是策略的核心入口。

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `context` | `StrategyContext` | 当前时间、Bar 和账户状态 |

**返回**：有交易信号时返回 `Order`，无信号时返回 `None`。
**异常**：子类未实现时不能实例化，并由 Python 抛出 `TypeError`。

## 8. Order（订单）

**模块**：`src.engine.trade`
**状态**：已实现

### 8.1 枚举

| 枚举 | 可选值 |
| --- | --- |
| `OrderSide` | `BUY = "buy"`、`SELL = "sell"` |
| `OrderType` | `MARKET = "market"`、`LIMIT = "limit"` |
| `OrderStatus` | `CREATED`、`SUBMITTED`、`FILLED`、`CANCELLED`、`REJECTED` |

### 8.2 属性

| 属性 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `symbol` | `str` | 无 | 六位股票代码 |
| `side` | `OrderSide` | 无 | 买卖方向 |
| `quantity` | `int` | 无 | 委托股数 |
| `order_type` | `OrderType` | `MARKET` | 市价单或限价单 |
| `limit_price` | `Optional[float]` | `None` | 限价单价格 |
| `created_at` | `datetime` | 当前时间 | 创建时间 |
| `order_id` | `str` | 自动生成 | 订单唯一标识 |
| `status` | `OrderStatus` | `CREATED` | 订单状态 |

### 8.3 构造方法

#### `Order(symbol: str, side: OrderSide, quantity: int, order_type: OrderType = OrderType.MARKET, limit_price: Optional[float] = None)`

**返回**：通过基础校验的新订单。
**异常**：

- 股票代码不是六位数字时抛出 `ValueError`；
- `quantity <= 0` 时抛出 `ValueError`；
- 限价单未提供正数限价时抛出 `ValueError`；
- 市价单设置 `limit_price` 时抛出 `ValueError`。

## 9. Trade（成交）

**模块**：`src.engine.trade`
**状态**：已实现

### 9.1 属性

| 属性 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `order_id` | `str` | 无 | 来源订单标识 |
| `symbol` | `str` | 无 | 六位股票代码 |
| `side` | `OrderSide` | 无 | 买卖方向 |
| `quantity` | `int` | 无 | 成交股数 |
| `price` | `float` | 无 | 成交单价 |
| `commission` | `float` | `0.0` | 手续费 |
| `traded_at` | `datetime` | 当前时间 | 成交时间 |

### 9.2 构造方法

#### `Trade(order_id: str, symbol: str, side: OrderSide, quantity: int, price: float, commission: float = 0.0)`

**返回**：不可变成交记录。
**异常**：订单标识为空、代码非法、数量或价格不为正、手续费为负时抛出 `ValueError`。

### 9.3 只读属性

#### `gross_amount -> float`

返回未计手续费的成交金额，即 `quantity * price`。

## 10. Position（单只股票持仓）

**模块**：`src.engine.portfolio`
**状态**：已实现

### 10.1 属性

| 属性 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `symbol` | `str` | 无 | 六位股票代码 |
| `quantity` | `int` | `0` | 当前持仓股数 |
| `average_cost` | `float` | `0.0` | 持仓平均成本 |
| `market_price` | `float` | `0.0` | 最近市场价格 |

### 10.2 构造方法

#### `Position(symbol: str, quantity: int = 0, average_cost: float = 0.0, market_price: float = 0.0)`

**异常**：代码非法、持仓为负、成本价或市场价为负时抛出 `ValueError`。

### 10.3 只读属性

| 属性 | 返回类型 | 计算方式 |
| --- | --- | --- |
| `market_value` | `float` | `quantity * market_price` |
| `unrealized_pnl` | `float` | `quantity * (market_price - average_cost)` |

## 11. Portfolio（资金与持仓账户）

**模块**：`src.engine.portfolio`
**状态**：已实现

### 11.1 属性

| 属性 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `initial_cash` | `float` | 无 | 初始资金 |
| `cash` | `Optional[float]` | `None` | 可用现金；`None` 时取初始资金 |
| `positions` | `Dict[str, Position]` | 空字典 | 按股票代码保存的持仓 |

### 11.2 构造方法

#### `Portfolio(initial_cash: float, cash: Optional[float] = None, positions: Dict[str, Position] = <factory>)`

**返回**：资金账户。
**异常**：初始资金不为正或现金为负时抛出 `ValueError`。

### 11.3 已实现接口

#### `market_value -> float`

返回全部 `Position.market_value` 之和。

#### `total_equity -> float`

返回 `cash + market_value`。

#### `get_position(symbol: str) -> Optional[Position]`

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `symbol` | `str` | 六位股票代码 |

**返回**：对应 `Position`；未持有时返回 `None`。

### 11.4 成交记账接口

#### `update_market_price(symbol: str, price: float) -> None`

更新指定持仓的最近市场价格。`price <= 0` 时抛出 `ValueError`。

#### `apply_trade(trade: Trade) -> None`

根据成交方向统一更新现金、持仓数量和平均成本：

- 买入：现金减少 `gross_amount + commission`，按加权平均法更新成本；
- 卖出：现金增加 `gross_amount - commission`，持仓清零后删除该 `Position`。

资金不足或持仓不足时抛出 `ValueError`。该方法只接受 `Broker` 已生成的成交，不负责决定成交价格。

## 12. Broker（模拟券商）

**模块**：`src.engine.broker`
**状态**：已实现

### 12.1 属性

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `portfolio` | `Portfolio` | 需要更新的账户 |
| `commission_rate` | `float` | 按成交金额计算的手续费率 |
| `lot_size` | `int` | A 股买入交易单位 |

### 12.2 构造方法

#### `Broker(portfolio: Portfolio, commission_rate: float = 0.0003, lot_size: int = 100)`

**异常**：手续费率为负或交易单位不为正时抛出 `ValueError`。

### 12.3 公开方法

#### `execute_order(order: Order, execution_bar: Bar) -> Optional[Trade]`

校验上一交易日产生的订单，并使用当前交易日 Bar 的 `open` 模拟成交。

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `order` | `Order` | 无 | 待执行订单 |
| `execution_bar` | `Bar` | 无 | T+1 日不可变标准日线，成交价固定取 `open` |

**成功时**：

1. 将订单状态更新为 `SUBMITTED`；
2. 读取 `execution_bar.open`，校验股票代码、限价、买入手数、资金或持仓；
3. 计算 `commission = execution_bar.open * quantity * commission_rate`；
4. 创建 `Trade` 并调用 `portfolio.apply_trade()`；
5. 将订单状态更新为 `FILLED`，返回 `Trade`。

**失败时**：将订单状态更新为 `REJECTED`，返回 `None`。限价判断遵循第 4.2 节，基础阶段不支持部分成交。

## 13. BacktestConfig（回测配置）

**模块**：`src.engine.engine`
**状态**：已实现

### 13.1 属性

| 属性 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `start_date` | `date` | 无 | 回测开始日期 |
| `end_date` | `date` | 无 | 回测结束日期 |
| `initial_cash` | `float` | `1_000_000.0` | 初始资金 |
| `commission_rate` | `float` | `0.0003` | 手续费率 |
| `lot_size` | `int` | `100` | A 股买入交易单位 |

### 13.2 构造方法

#### `BacktestConfig(start_date: date, end_date: date, initial_cash: float = 1_000_000.0, commission_rate: float = 0.0003, lot_size: int = 100)`

**返回**：不可变配置对象。
**异常**：日期倒置、初始资金不为正、手续费率为负或交易单位不为正时抛出 `ValueError`。

成交价格不作为可配置参数，统一遵循第 4 节的 T+1 开盘成交约定。

## 14. BacktestEngine（回测引擎）

**模块**：`src.engine.engine`
**状态**：已实现

### 14.1 属性

| 属性 | 类型 | 状态 | 说明 |
| --- | --- | --- | --- |
| `config` | `BacktestConfig` | 已实现 | 回测参数 |
| `strategy` | `BaseStrategy` | 已实现 | 策略实例 |
| `portfolio` | `Portfolio` | 已实现 | 资金账户 |
| `state` | `EngineState` | 已实现 | `CREATED`、`RUNNING`、`FINISHED` 或 `FAILED` |
| `orders` | `List[Order]` | 已实现 | 全部订单记录 |
| `trades` | `List[Trade]` | 已实现 | 全部成交记录 |
| `data_feed` | `Optional[DataFeed]` | 已实现 | 已加载的日线数据源 |
| `broker` | `Optional[Broker]` | 已实现 | 模拟券商；未注入时按配置自动创建 |

### 14.2 构造方法

#### `BacktestEngine(config: BacktestConfig, strategy: BaseStrategy, portfolio: Optional[Portfolio] = None, data_feed: Optional[DataFeed] = None, broker: Optional[Broker] = None)`

`portfolio` 为 `None` 时，使用 `config.initial_cash` 自动创建账户。
`data_feed` 可传入已经加载行情的 DataFeed，也可以稍后使用 `set_data_feed()` 注入。
`broker` 可传入使用同一 Portfolio 的 Broker；省略时由 `run()` 按配置自动创建。

**异常**：外部账户的 `initial_cash` 与配置不一致时抛出 `ValueError`。

### 14.3 公开接口

#### `set_data_feed(data_feed: DataFeed) -> None`

向引擎注入已经加载数据的 `DataFeed`。

#### `set_broker(broker: Broker) -> None`

向引擎注入 `Broker`。引擎必须校验 `broker.portfolio is self.portfolio`，避免成交更新到其他账户。

#### `run() -> None`

执行完整回测主循环：

1. 校验 `data_feed` 已注入；未显式注入 Broker 时按配置自动创建；
2. 将状态设为 `RUNNING` 并调用 `strategy.initialize()`；
3. 循环调用 `data_feed.next()`；
4. 使用当前 Bar 的 `open` 执行上一交易日产生的待处理订单；
5. 成交成功时将 `Trade` 保存到 `trades`，并由 `Portfolio` 完成记账；
6. 使用当前 Bar 的 `close` 更新对应持仓的市场价格；
7. 在当前交易日收盘后创建 `StrategyContext` 并调用 `strategy.on_bar(context)`；
8. 策略返回订单时保存到 `orders`，等待下一根 Bar 执行；
9. 数据遍历结束后，将没有 T+1 Bar 的订单标记为 `CANCELLED`；
10. 将状态设为 `FINISHED`；发生未处理异常时将状态设为 `FAILED` 并继续向上抛出异常。

**返回**：`None`。结果通过 `portfolio`、`orders` 和 `trades` 获取。
**异常**：数据源未注入或数据为空时抛出 `ValueError`。

## 15. BuyAndHoldStrategy（买入持有策略）

**模块**：`src.strategy.buy_hold`
**状态**：已实现

### 15.1 职责

在第一根 Bar 收盘后只产生一次买入订单，按可用现金和手续费估算可买的整手数量，之后不再主动卖出。

### 15.2 构造方法

#### `BuyAndHoldStrategy(lot_size: int = 100, commission_rate: float = 0.0003, name: Optional[str] = None)`

**异常**：交易单位不为正或手续费率为负时抛出 `ValueError`。

### 15.3 公开方法

#### `initialize() -> None`

重置首次下单状态，由引擎在回测开始前调用。

#### `on_bar(context: StrategyContext) -> Optional[Order]`

第一根 Bar 收盘后返回买入订单；已经提交过订单或资金不足一手时返回 `None`。

## 16. 技术策略

三个技术策略都遵循“当前 Bar 收盘产生信号、下一交易日开盘成交”的引擎约定，
默认按可用资金买入整手股票、按当前持仓数量全部卖出，不做空。

| 策略 | 默认参数 | 买入条件 | 卖出条件 |
| --- | --- | --- | --- |
| `DualMovingAverageStrategy` | `short_window=5`, `long_window=20` | 短均线上穿长均线（金叉） | 短均线下穿长均线（死叉） |
| `MomentumStrategy` | `lookback=20`, `threshold=0.0` | 回看收益率大于阈值 | 回看收益率小于等于阈值 |
| `MeanReversionStrategy` | `window=30`, `num_std=2.5` | 收盘价跌破布林带下轨 | 收盘价突破布林带上轨 |

三个类分别位于 `src.strategy.dual_ma`、`src.strategy.momentum` 和
`src.strategy.mean_reversion`，也可从 `src.strategy` 公共包直接导入。

## 17. 完整使用示例

以下示例使用已实现的最小回测闭环：

```python
from datetime import date

from src.data.data_feed import DataFeed
from src.engine.engine import BacktestConfig, BacktestEngine
from src.engine.trade import Order, OrderSide
from src.strategy.base import BaseStrategy, StrategyContext


class BuyAndHoldStrategy(BaseStrategy):
    """首次收到行情时尽量全仓买入，之后一直持有。"""

    def initialize(self) -> None:
        """重置策略状态。"""

        self.has_bought = False

    def on_bar(self, context: StrategyContext):
        """首次调用时产生买入订单。"""

        if self.has_bought:
            return None
        self.has_bought = True
        estimated_unit_cost = context.bar.close * 1.0003
        quantity = int(float(context.portfolio.cash) // (estimated_unit_cost * 100)) * 100
        if quantity <= 0:
            return None
        return Order(symbol=context.bar.stock_code, side=OrderSide.BUY, quantity=quantity)


config = BacktestConfig(
    start_date=date(2024, 1, 1),
    end_date=date(2024, 12, 31),
    initial_cash=1_000_000.0,
)
data_feed = DataFeed().load_stock_data(
    stock_code="600519",
    start_date=config.start_date,
    end_date=config.end_date,
    adjust_type="qfq",
)
engine = BacktestEngine(
    config=config,
    strategy=BuyAndHoldStrategy(),
    data_feed=data_feed,
)
engine.run()

print(engine.portfolio.total_equity)
print(engine.orders)
print(engine.trades)
```

该示例中，策略在第一根 Bar 收盘后产生订单；如果存在第二根 Bar，订单按第二根 Bar 的 `open` 成交。

## 18. 异常与处理约定

| 场景 | 处理方式 |
| --- | --- |
| 股票代码、日期或复权参数非法 | 抛出 `ValueError`，调用方修正参数 |
| 数据库文件不存在 | 抛出 `FileNotFoundError` |
| 查询结果为空 | `DataFeed.load_stock_data()` 抛出 `ValueError` |
| 资金不足、持仓不足或订单不符合交易单位 | `Broker` 将订单标记为 `REJECTED`，返回 `None` |
| T+1 开盘价不满足限价条件 | `Broker` 将订单标记为 `REJECTED`，不生成 `Trade` |
| 最后一个交易日产生的订单没有 T+1 Bar | 引擎将订单标记为 `CANCELLED` |
| 引擎未注入数据源 | `BacktestEngine.run()` 抛出 `ValueError` |
| 回测主循环出现未处理异常 | 引擎状态改为 `FAILED`，异常继续向上抛出 |

## 19. 第一阶段边界

第一阶段暂不实现涨跌停、停牌撮合、滑点、印花税、最低佣金、部分成交、撤单、融资融券、多策略并行和绩效指标。验收目标是使用买入持有策略跑通一只 A 股的日线数据，并能查看最终资金、持仓、订单和成交记录。
