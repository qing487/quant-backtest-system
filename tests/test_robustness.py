import sqlite3
from datetime import date, timedelta

from src.backtest.robustness import analyze_top_return_exclusions


def make_database(path):
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE daily_price (stock_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, amount REAL, amplitude REAL, pct_change REAL, change REAL, turnover_rate REAL, adjust_type TEXT)"
        )
        rows = []
        for code_index in range(6):
            code = f"6005{19 + code_index:02d}"
            for day in range(25):
                close = 10 + ((day + code_index) % 5)
                trade_date = date(2024, 1, 1) + timedelta(days=day)
                rows.append(
                    (
                        code,
                        trade_date.isoformat(),
                        close,
                        close + 1,
                        close - 1,
                        close,
                        1000,
                        close * 1000,
                        None,
                        None,
                        None,
                        None,
                        "qfq",
                    )
                )
        connection.executemany(
            "INSERT INTO daily_price VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )


def test_dual_ma_is_supported_by_robustness_analysis(tmp_path):
    database = tmp_path / "prices.db"
    make_database(database)

    results, failures = analyze_top_return_exclusions(
        [f"6005{19 + index:02d}" for index in range(6)],
        date(2024, 1, 1),
        date(2024, 1, 25),
        "dual_ma",
        database,
        short_window=2,
        long_window=3,
    )

    assert failures == []
    assert [result.exclusion for result in results] == [
        "top_10_percent",
        "top_5",
        "top_1",
    ]
    assert all(result.strategy == "dual_ma" for result in results)
    assert [result.excluded_count for result in results] == [1, 5, 1]
