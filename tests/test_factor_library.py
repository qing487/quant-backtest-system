import sqlite3
from datetime import date

import pandas as pd
import pytest

from src.data.database import initialize_database
from src.factors import factor_library


def test_fetch_normalizes_report_period_and_factor_values(monkeypatch):
    raw = pd.DataFrame(
        {
            "报告期": ["2024-12-31", "2025-12-31", "2025-12-31"],
            "市盈率": ["31.5", "28.2", "28.2"],
            "市净率": ["8.1", "7.4", "7.4"],
            "净资产收益率": ["12.5%", "14.0%", "14.0%"],
            "净利润同比增长率": ["10.0%", "15.5%", "15.5%"],
            "销售毛利率": ["90.1%", "90.3%", "90.3%"],
        }
    )
    captured = {}

    def fake_indicator(**kwargs):
        captured.update(kwargs)
        return raw

    monkeypatch.setattr(
        factor_library.ak, "stock_financial_analysis_indicator", fake_indicator
    )

    result = factor_library.fetch_fundamental_factors("600519")

    assert captured == {"symbol": "600519"}
    assert result["report_date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2025-12-31",
        "2024-12-31",
    ]
    assert result["stock_code"].tolist() == ["600519", "600519"]
    assert result.loc[0, "roe"] == 14.0
    assert result.loc[0, "gross_margin"] == 90.3


def test_fetch_accepts_akshare_sina_date_column(monkeypatch):
    raw = pd.DataFrame(
        {
            "日期": ["2025-06-30"],
            "市盈率": [22.1],
            "市净率": [3.2],
            "净资产收益率": [11.0],
            "净利润同比增长率": [8.0],
            "销售毛利率": [35.0],
        }
    )
    monkeypatch.setattr(
        factor_library.ak,
        "stock_financial_analysis_indicator",
        lambda **_: raw,
    )

    result = factor_library.fetch_fundamental_factors("000001")

    assert result.loc[0, "report_date"] == pd.Timestamp("2025-06-30")
    assert set(factor_library.FACTOR_COLUMNS).issubset(result.columns)


def test_fetch_fills_valuation_and_calculates_missing_gross_margin(monkeypatch):
    financial = pd.DataFrame(
        {
            "日期": ["2025-03-31", "2025-06-30"],
            "净资产收益率(%)": [8.0, 12.0],
            "净利润增长率(%)": [6.0, 9.0],
            "销售毛利率(%)": [None, None],
            "主营业务成本率(%)": [20.0, 25.0],
        }
    )
    valuation = pd.DataFrame(
        {
            "数据日期": ["2025-03-28", "2025-04-01", "2025-06-30"],
            "PE(TTM)": [10.0, 99.0, 12.0],
            "PE(静)": [11.0, 100.0, 13.0],
            "市净率": [2.0, 9.0, 2.5],
        }
    )
    monkeypatch.setattr(
        factor_library.ak,
        "stock_financial_analysis_indicator",
        lambda **_: financial,
    )
    monkeypatch.setattr(factor_library.ak, "stock_value_em", lambda **_: valuation)

    result = factor_library.fetch_fundamental_factors("600519")

    assert result["pe"].tolist() == [12.0, 10.0]
    assert result["pb"].tolist() == [2.5, 2.0]
    assert result["profit_growth"].tolist() == [9.0, 6.0]
    assert result["gross_margin"].tolist() == [75.0, 80.0]


def test_fetch_returns_empty_on_api_error(monkeypatch):
    def fail(**_):
        raise RuntimeError("network unavailable")

    monkeypatch.setattr(factor_library.ak, "stock_financial_analysis_indicator", fail)

    assert factor_library.fetch_fundamental_factors("600519").empty


def test_get_latest_fundamental_returns_latest_values(monkeypatch):
    frame = pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2025-12-31"]),
            "pe": [28.2],
            "pb": [7.4],
            "roe": [14.0],
            "profit_growth": [15.5],
            "gross_margin": [90.3],
            "stock_code": ["600519"],
        }
    )
    monkeypatch.setattr(factor_library, "fetch_fundamental_factors", lambda _: frame)

    assert factor_library.get_latest_fundamental("600519") == {
        "pe": 28.2,
        "pb": 7.4,
        "roe": 14.0,
        "profit_growth": 15.5,
        "gross_margin": 90.3,
    }


def test_schema_creates_factor_values_table_and_primary_key():
    conn = sqlite3.connect(":memory:")
    try:
        initialize_database(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info('factor_values')")}
        assert columns == {
            "stock_code",
            "report_date",
            "pe",
            "pb",
            "roe",
            "profit_growth",
            "gross_margin",
        }

        conn.execute(
            """
            INSERT INTO factor_values
                (stock_code, report_date, pe, pb, roe, profit_growth, gross_margin)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            ("600519", "2025-12-31", 28.2, 7.4, 14.0, 15.5, 90.3),
        )
        conn.commit()

        duplicate = (
            "600519",
            "2025-12-31",
            29.0,
            7.5,
            14.1,
            15.6,
            90.4,
        )
        try:
            conn.execute(
                """
                INSERT INTO factor_values
                    (stock_code, report_date, pe, pb, roe, profit_growth, gross_margin)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                duplicate,
            )
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("factor_values 主键未阻止重复报告期")
    finally:
        conn.close()


def _make_factor_database(path):
    with sqlite3.connect(path) as conn:
        initialize_database(conn)
        conn.executemany(
            """
            INSERT INTO factor_values
                (stock_code, report_date, pe, pb, roe, profit_growth, gross_margin)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("600519", "2024-12-31", 30.0, 9.0, 12.0, 10.0, 90.0),
                ("000001", "2025-03-31", 8.0, 1.0, 11.0, 8.0, 35.0),
                ("600519", "2025-03-31", 28.0, 8.0, 13.0, 12.0, 91.0),
            ],
        )


def test_query_factor_values_returns_sorted_typed_dataframe(tmp_path):
    db = tmp_path / "factors.db"
    _make_factor_database(db)

    result = factor_library.query_factor_values(db)

    assert result.columns.tolist() == list(factor_library.FACTOR_VALUE_COLUMNS)
    assert result["stock_code"].tolist() == ["000001", "600519", "600519"]
    assert pd.api.types.is_string_dtype(result["stock_code"])
    assert pd.api.types.is_datetime64_any_dtype(result["report_date"])


def test_query_factor_values_filters_codes_dates_and_columns(tmp_path):
    db = tmp_path / "factors.db"
    _make_factor_database(db)

    result = factor_library.query_factor_values(
        db,
        stock_codes="600519",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 12, 31),
        factors=["roe", "pe"],
    )

    assert result.columns.tolist() == ["stock_code", "report_date", "roe", "pe"]
    assert result.to_dict("records") == [
        {
            "stock_code": "600519",
            "report_date": pd.Timestamp("2025-03-31"),
            "roe": 13.0,
            "pe": 28.0,
        }
    ]


def test_query_factor_values_validates_filters_and_preserves_empty_schema(tmp_path):
    db = tmp_path / "factors.db"
    _make_factor_database(db)

    empty = factor_library.query_factor_values(
        db, stock_codes=[], factors="pe"
    )
    assert empty.empty
    assert empty.columns.tolist() == ["stock_code", "report_date", "pe"]
    with pytest.raises(ValueError, match="不支持的因子字段"):
        factor_library.query_factor_values(db, factors="unknown")
    with pytest.raises(ValueError, match="开始日期"):
        factor_library.query_factor_values(
            db, start_date=date(2025, 2, 1), end_date=date(2025, 1, 1)
        )
