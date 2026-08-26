"""Global project settings with optional environment-variable overrides."""

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # Environment variables still work without file loading.
    load_dotenv = None


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if load_dotenv is not None:
    load_dotenv(PROJECT_ROOT / ".env")


def _path_setting(name: str, default: Path) -> Path:
    """Return an absolute path from an environment override or project default."""

    configured = os.getenv(name)
    path = Path(configured).expanduser() if configured else default
    return path if path.is_absolute() else PROJECT_ROOT / path


DATA_DIR = _path_setting("QBT_DATA_DIR", PROJECT_ROOT / "data")
RAW_DATA_DIR = _path_setting("QBT_RAW_DATA_DIR", DATA_DIR / "raw")
PROCESSED_DATA_DIR = _path_setting("QBT_PROCESSED_DATA_DIR", DATA_DIR / "processed")
DATABASE_DIR = _path_setting("QBT_DATABASE_DIR", DATA_DIR / "database")
DATABASE_PATH = _path_setting("QBT_DATABASE_PATH", DATABASE_DIR / "stock_data.db")
REPORT_DIR = _path_setting("QBT_REPORT_DIR", DATA_DIR / "reports")
UNIVERSE_PATH = _path_setting(
    "QBT_UNIVERSE_PATH", PROJECT_ROOT / "config" / "backtest_universe.txt"
)
DATABASE_URL = os.getenv("QBT_DATABASE_URL", f"sqlite:///{DATABASE_PATH}")

DEFAULT_INITIAL_CASH = float(os.getenv("QBT_INITIAL_CASH", "1000000"))
DEFAULT_COMMISSION_RATE = float(os.getenv("QBT_COMMISSION_RATE", "0.0003"))
DEFAULT_STAMP_DUTY_RATE = float(os.getenv("QBT_STAMP_DUTY_RATE", "0.0005"))
