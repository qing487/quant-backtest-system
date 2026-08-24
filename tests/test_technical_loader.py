import sqlite3
from datetime import date

import pandas as pd

from src.data.database import initialize_database
from src.factors.technical_loader import load_stock_technical_factors


def test_load_stock_technical_factors_writes_rows(tmp_path):
    conn = sqlite3.connect(tmp_path / "f.db")
    initialize_database(conn)
    rows = [("000001", f"2024-01-{i:02d}", 10+i, 11+i, 9+i, 10+i, 1000+i) for i in range(1, 31)]
    conn.executemany("INSERT INTO daily_price (stock_code, trade_date, open, high, low, close, volume, amount, adjust_type) VALUES (?,?,?,?,?,?,?,?,'qfq')", [(a,b,c,d,e,f,g,g*c) for a,b,c,d,e,f,g in rows])
    count = load_stock_technical_factors(conn, "000001", date(2024,1,1), date(2024,1,30))
    assert count == 30
    assert conn.execute("SELECT COUNT(*) FROM technical_factor_values").fetchone()[0] == 30
    conn.close()
