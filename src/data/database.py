import sqlite3
import pandas as pd
from pathlib import Path
import logging
import time

# ==================== 配置 ====================
DB_PATH = Path("/Users/jingchen/Desktop/quant-backtest-system/data/stock_data.db")
PROCESSED_DIR = Path("/Users/jingchen/Desktop/quant-backtest-system/data/processed")
ADJUST_DIRS = ["qfq", "hfq", "none"]
BATCH_SIZE = 10000

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

def get_imported_files(conn):
    query = "SELECT DISTINCT stock_code, adjust_type FROM daily_price"
    df = pd.read_sql_query(query, conn)
    return set(zip(df["stock_code"], df["adjust_type"]))

def import_single_file(conn, csv_path, adjust_type):
    try:
        df = pd.read_csv(csv_path)
    except Exception as e:
        logger.error(f"读取失败: {csv_path.name}, {e}")
        return 0
    if df.empty:
        return 0
    if "adjust_type" not in df.columns:
        df["adjust_type"] = adjust_type
    total_rows = len(df)
    inserted = 0
    for start in range(0, total_rows, BATCH_SIZE):
        batch = df.iloc[start:start+BATCH_SIZE]
        try:
            batch.to_sql("daily_price", conn, if_exists="append", index=False, method="multi")
            inserted += len(batch)
        except Exception as e:
            logger.error(f"批次导入失败 ({csv_path.name}): {e}")
            for _, row in batch.iterrows():
                try:
                    row.to_frame().T.to_sql("daily_price", conn, if_exists="append", index=False)
                    inserted += 1
                except Exception as row_e:
                    logger.warning(f"跳过异常行: {row_e}")
    return inserted

def import_all(limit=None, force=False):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    total_files = 0
    total_rows = 0
    skipped = 0
    failed = 0
    if not force:
        imported_set = get_imported_files(conn)
        logger.info(f"已存在 {len(imported_set)} 个股票-复权组合")
    else:
        imported_set = set()
        logger.info("强制模式：重新导入所有")
    for adjust_type in ADJUST_DIRS:
        folder = PROCESSED_DIR / adjust_type
        if not folder.exists():
            continue
        csv_files = list(folder.glob("*.csv"))
        logger.info(f"开始导入 {adjust_type} 目录，共 {len(csv_files)} 个文件")
        for idx, csv_path in enumerate(csv_files, 1):
            stock_code = csv_path.stem
            if (stock_code, adjust_type) in imported_set and not force:
                if limit is None or idx <= limit:
                    logger.info(f"[{idx}/{len(csv_files)}] 跳过: {stock_code} ({adjust_type})")
                skipped += 1
                continue
            if limit and idx > limit:
                logger.info(f"达到测试上限 {limit}，停止导入此目录")
                break
            logger.info(f"[{idx}/{len(csv_files)}] 正在导入: {stock_code} ({adjust_type})")
            rows = import_single_file(conn, csv_path, adjust_type)
            if rows > 0:
                total_rows += rows
                total_files += 1
                imported_set.add((stock_code, adjust_type))
                logger.info(f"  ✅ 导入成功: {rows} 行")
            else:
                failed += 1
                logger.warning(f"  ❌ 导入失败: {csv_path.name}")
            conn.commit()
            time.sleep(0.05)
    conn.close()
    logger.info(f"\n📊 完成！成功: {total_files}, 跳过: {skipped}, 失败: {failed}, 总行数: {total_rows}")

# ========== 直接运行 ==========
import_all()  # 不限制数量，全量导入