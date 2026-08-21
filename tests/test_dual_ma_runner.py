from datetime import date
import sqlite3

from src.backtest.dual_ma_runner import run_dual_ma
from src.backtest.reporting import write_daily_equity_report


def test_run_dual_ma_skips_missing_symbols(tmp_path):
    db = tmp_path / "data.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE daily_price (stock_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, amount REAL, amplitude REAL, pct_change REAL, change REAL, turnover_rate REAL, adjust_type TEXT)")
        rows = [("600519", f"2024-01-{day:02d}", close, close + 1, close - 1, close, 1, 1, None, None, None, None, "qfq") for day, close in enumerate([10, 9, 8, 9, 10, 11], 1)]
        conn.executemany("INSERT INTO daily_price VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    results, failures = run_dual_ma(["600519", "000001"], date(2024, 1, 1), date(2024, 1, 6), db, 2, 3)
    assert [item.stock_code for item in results] == ["600519"]
    assert failures == ["000001"]
    result = results[0]
    assert result.annualized_return == 0
    assert 0 <= result.max_drawdown <= 1
    assert result.sharpe_ratio == result.sharpe_ratio
    assert len(result.equity_history) == result.bars
    assert result.equity_history[0][0] == date(2024, 1, 1)

    output = tmp_path / "daily_equity.csv"
    write_daily_equity_report(results, output)
    lines = output.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "stock_code,trade_date,equity"
    assert len(lines) == result.bars + 1
