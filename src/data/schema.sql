-- Canonical SQLite schema for the A-share backtest database.
-- Keep this file as the source of truth for fresh database initialization.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS daily_price (
    stock_code TEXT NOT NULL
        CHECK (
            length(stock_code) = 6
            AND stock_code NOT GLOB '*[^0-9]*'
        ),
    trade_date TEXT NOT NULL
        CHECK (
            length(trade_date) = 10
            AND substr(trade_date, 5, 1) = '-'
            AND substr(trade_date, 8, 1) = '-'
            AND trade_date NOT GLOB '*[^0-9-]*'
        ),
    open REAL NOT NULL CHECK (open > 0),
    high REAL NOT NULL CHECK (high > 0),
    low REAL NOT NULL CHECK (low > 0),
    close REAL NOT NULL CHECK (close > 0),
    volume REAL NOT NULL CHECK (volume >= 0),
    amount REAL NOT NULL CHECK (amount >= 0),
    amplitude REAL CHECK (amplitude IS NULL OR amplitude >= 0),
    pct_change REAL,
    change REAL,
    turnover_rate REAL CHECK (turnover_rate IS NULL OR turnover_rate >= 0),
    adjust_type TEXT NOT NULL CHECK (adjust_type IN ('qfq', 'hfq', 'none')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_code, trade_date, adjust_type),
    CHECK (high >= low),
    CHECK (high >= open AND high >= close),
    CHECK (low <= open AND low <= close)
);

CREATE TABLE IF NOT EXISTS data_sync_log (
    sync_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_code TEXT NOT NULL
        CHECK (
            length(stock_code) = 6
            AND stock_code NOT GLOB '*[^0-9]*'
        ),
    adjust_type TEXT NOT NULL CHECK (adjust_type IN ('qfq', 'hfq', 'none')),
    last_trade_date TEXT CHECK (
        last_trade_date IS NULL
        OR (
            length(last_trade_date) = 10
            AND substr(last_trade_date, 5, 1) = '-'
            AND substr(last_trade_date, 8, 1) = '-'
            AND last_trade_date NOT GLOB '*[^0-9-]*'
        )
    ),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'success', 'failed')),
    retry_count INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
    started_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT,
    error_message TEXT,
    UNIQUE (stock_code, adjust_type)
);

CREATE TABLE IF NOT EXISTS daily_price_rejected (
    stock_code TEXT,
    trade_date TEXT,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    amount REAL,
    amplitude REAL,
    pct_change REAL,
    change REAL,
    turnover_rate REAL,
    adjust_type TEXT,
    rejection_reason TEXT NOT NULL,
    rejected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (stock_code, trade_date, adjust_type)
);

-- Periodic fundamental factors. Values are stored in the units returned by
-- AKShare (for example, ROE and margins are percentage points).
CREATE TABLE IF NOT EXISTS factor_values (
    stock_code TEXT NOT NULL
        CHECK (
            length(stock_code) = 6
            AND stock_code NOT GLOB '*[^0-9]*'
        ),
    report_date TEXT NOT NULL
        CHECK (
            length(report_date) = 10
            AND substr(report_date, 5, 1) = '-'
            AND substr(report_date, 8, 1) = '-'
            AND report_date NOT GLOB '*[^0-9-]*'
        ),
    pe REAL,
    pb REAL,
    roe REAL,
    profit_growth REAL,
    gross_margin REAL,
    PRIMARY KEY (stock_code, report_date)
);

DROP INDEX IF EXISTS idx_stock_code;
DROP INDEX IF EXISTS idx_trade_date;
DROP INDEX IF EXISTS idx_adjust_type;

CREATE INDEX IF NOT EXISTS idx_date_stock
    ON daily_price(trade_date, stock_code);

CREATE INDEX IF NOT EXISTS idx_stock_date
    ON daily_price(stock_code, trade_date);
