from datetime import date, datetime

from src.backtest.reporting import write_html_backtest_report
from src.backtest.technical_strategy_runner import TechnicalStrategyResult
from src.engine.trade import OrderSide, Trade


def test_write_html_backtest_report_embeds_charts_parameters_and_trades(tmp_path):
    trade = Trade(
        "order-1",
        "600519",
        OrderSide.BUY,
        100,
        10.0,
        commission=3.0,
        traded_at=datetime(2024, 2, 1),
    )
    result = TechnicalStrategyResult(
        stock_code="600519",
        bars=45,
        trades=1,
        initial_equity=100_000,
        final_equity=110_000,
        equity_history=tuple(
            (date(2024, month, 1), 100_000 + month * 1_000) for month in range(1, 4)
        ),
        trade_history=(trade,),
    )

    output = write_html_backtest_report(
        [result],
        tmp_path / "report.html",
        strategy_name="Momentum",
        parameters={"Lookback": 20, "Start date": date(2024, 1, 1)},
    )

    content = output.read_text(encoding="utf-8")
    assert output.exists()
    assert "Momentum Backtest Report" in content
    assert "Lookback" in content
    assert "data:image/png;base64," in content
    assert "Trade Records" in content
    assert "600519" in content
    assert "buy" in content


def test_write_html_backtest_report_handles_runs_without_trades(tmp_path):
    result = TechnicalStrategyResult(
        stock_code="600519",
        bars=2,
        trades=0,
        initial_equity=100,
        final_equity=101,
        equity_history=((date(2024, 1, 1), 100), (date(2024, 1, 2), 101)),
    )

    output = write_html_backtest_report(
        [result], tmp_path / "report.html", strategy_name="Momentum", parameters={}
    )

    assert "No trades" in output.read_text(encoding="utf-8")
