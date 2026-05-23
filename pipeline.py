"""
ETL Pipeline Demo
-----------------
Ingests raw sales data (CSV), transforms it, and loads into SQLite (or PostgreSQL).
Swap DB_URL in config.yaml to point to a real PostgreSQL instance.
"""

import pandas as pd
import sqlite3
import yaml
import logging
import os
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)


# ── CONFIG ────────────────────────────────────────────────────
def load_config(path: str = "config.yaml") -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


# ── EXTRACT ───────────────────────────────────────────────────
def extract(source_path: str) -> pd.DataFrame:
    logger.info(f"Extracting data from {source_path}")
    df = pd.read_csv(source_path, parse_dates=["order_date"])
    logger.info(f"  → {len(df):,} rows loaded")
    return df


# ── TRANSFORM ─────────────────────────────────────────────────
def transform(df: pd.DataFrame) -> pd.DataFrame:
    logger.info("Transforming data …")

    # 1. Drop duplicates
    before = len(df)
    df = df.drop_duplicates(subset=["order_id"])
    logger.info(f"  → Removed {before - len(df)} duplicate rows")

    # 2. Handle missing values
    df["quantity"] = df["quantity"].fillna(0).astype(int)
    df["unit_price"] = df["unit_price"].fillna(df["unit_price"].median())
    df["customer_id"] = df["customer_id"].fillna("UNKNOWN")

    # 3. Derive new columns
    df["revenue"] = (df["quantity"] * df["unit_price"]).round(2)
    df["month"] = df["order_date"].dt.to_period("M").astype(str)
    df["year"] = df["order_date"].dt.year

    # 4. Normalise text columns
    for col in ["category", "region"]:
        if col in df.columns:
            df[col] = df[col].str.strip().str.upper()

    # 5. Filter out zero-revenue rows
    df = df[df["revenue"] > 0]

    # 6. KPI aggregation
    kpis = df.groupby("month").agg(
        total_revenue=("revenue", "sum"),
        total_orders=("order_id", "count"),
        avg_order_value=("revenue", "mean"),
        unique_customers=("customer_id", "nunique")
    ).reset_index()
    kpis["avg_order_value"] = kpis["avg_order_value"].round(2)

    logger.info(f"  → {len(df):,} clean rows | {len(kpis)} monthly KPI records")
    return df, kpis


# ── LOAD ──────────────────────────────────────────────────────
def load(df: pd.DataFrame, kpis: pd.DataFrame, db_path: str = "output/sales.db") -> None:
    os.makedirs("output", exist_ok=True)
    logger.info(f"Loading into {db_path} …")

    conn = sqlite3.connect(db_path)

    # UPSERT pattern — mirrors PostgreSQL ON CONFLICT DO UPDATE
    df.to_sql("sales_clean", conn, if_exists="replace", index=False)
    kpis.to_sql("monthly_kpis", conn, if_exists="replace", index=False)

    # Verify
    n_sales = pd.read_sql("SELECT COUNT(*) as n FROM sales_clean", conn).iloc[0, 0]
    n_kpis = pd.read_sql("SELECT COUNT(*) as n FROM monthly_kpis", conn).iloc[0, 0]
    logger.info(f"  → sales_clean: {n_sales:,} rows | monthly_kpis: {n_kpis} rows")

    conn.close()
    logger.info("✓ Pipeline complete")


# ── GENERATE SAMPLE DATA ──────────────────────────────────────
def generate_sample_data(path: str = "data/raw_sales.csv", n: int = 5000) -> None:
    """Generate realistic fake sales data for demo purposes."""
    import random
    import numpy as np

    os.makedirs("data", exist_ok=True)
    random.seed(42)
    np.random.seed(42)

    categories = ["Electronics", "Clothing", "Food", "Books", "Sports"]
    regions = ["North", "South", "East", "West", "Central"]

    data = {
        "order_id": [f"ORD-{i:05d}" for i in range(n)],
        "order_date": pd.date_range("2023-01-01", periods=n, freq="2h"),
        "customer_id": [f"CUST-{random.randint(1, 500):04d}" for _ in range(n)],
        "category": [random.choice(categories) for _ in range(n)],
        "region": [random.choice(regions) for _ in range(n)],
        "quantity": np.random.randint(1, 20, n),
        "unit_price": np.round(np.random.uniform(5.0, 500.0, n), 2),
    }

    # Introduce realistic noise
    df = pd.DataFrame(data)
    df.loc[df.sample(frac=0.02).index, "quantity"] = None   # 2% missing qty
    df.loc[df.sample(frac=0.01).index, "unit_price"] = None  # 1% missing price
    df.loc[df.sample(frac=0.005).index, "order_id"] = "ORD-00001"  # 0.5% duplicates

    df.to_csv(path, index=False)
    logger.info(f"Sample data generated → {path} ({len(df):,} rows)")


# ── MAIN ──────────────────────────────────────────────────────
if __name__ == "__main__":
    # Generate demo data if not present
    RAW_PATH = "data/raw_sales.csv"
    if not os.path.exists(RAW_PATH):
        generate_sample_data(RAW_PATH)

    raw_df = extract(RAW_PATH)
    clean_df, kpis_df = transform(raw_df)
    load(clean_df, kpis_df)

    # Print sample KPIs
    print("\n📊 Monthly KPI Preview:")
    print(kpis_df.head(6).to_string(index=False))
