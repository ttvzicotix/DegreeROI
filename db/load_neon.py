"""Load DegreeROI CSV data and 3NF schema into a managed PostgreSQL database (e.g., Neon).

Usage (PowerShell):
    $env:DATABASE_URL = "postgresql://<user>:<pass>@<host>/<db>?sslmode=require"
    python db/load_neon.py

Pass --reload to truncate and reload existing tables from scratch.
"""

from pathlib import Path
import os
import sys
import psycopg2

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "Dataset" / "college_major_roi.csv"
NORMALIZE_SQL_PATH = ROOT / "db" / "02-normalize.sql"

STAGING_DDL = """
CREATE TABLE IF NOT EXISTS graduate_staging (
    grad_id TEXT,
    major TEXT,
    major_category TEXT,
    institution_tier TEXT,
    institution_selectivity_pctile INTEGER,
    gpa NUMERIC,
    had_internship INTEGER,
    completed_on_time INTEGER,
    region TEXT,
    net_cost_usd NUMERIC,
    debt_usd NUMERIC,
    hs_baseline_10yr_usd NUMERIC,
    added_earnings_10yr_usd NUMERIC,
    earnings_10yr_usd NUMERIC,
    net_roi_usd NUMERIC,
    roi_pct NUMERIC,
    positive_roi INTEGER,
    high_roi INTEGER
);
CREATE INDEX IF NOT EXISTS idx_staging_major ON graduate_staging(major);
CREATE INDEX IF NOT EXISTS idx_staging_category ON graduate_staging(major_category);
"""

TABLES_TO_VERIFY = [
    "graduate_staging",
    "major",
    "graduate",
    "academics",
    "money",
    "roi_targets",
]


def main() -> int:
    reload_flag = "--reload" in sys.argv[1:]
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("Error: DATABASE_URL environment variable is not set.", file=sys.stderr)
        return 1

    if not CSV_PATH.is_file():
        print(f"Error: CSV file not found at {CSV_PATH}", file=sys.stderr)
        return 1
    if not NORMALIZE_SQL_PATH.is_file():
        print(f"Error: SQL file not found at {NORMALIZE_SQL_PATH}", file=sys.stderr)
        return 1

    normalize_sql = NORMALIZE_SQL_PATH.read_text(encoding="utf-8")

    with psycopg2.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(STAGING_DDL)

            if reload_flag:
                existing_tables = _get_existing_tables(cur)
                if existing_tables:
                    print(f"--reload specified: truncating {', '.join(existing_tables)}...")
                    cur.execute(f"TRUNCATE TABLE {', '.join(existing_tables)} CASCADE;")

            cur.execute("SELECT COUNT(*) FROM graduate_staging;")
            existing_rows = cur.fetchone()[0]

            if existing_rows == 0:
                print(f"Streaming {CSV_PATH.name} into graduate_staging...")
                with CSV_PATH.open("r", encoding="utf-8") as csv_file:
                    cur.copy_expert(
                        "COPY graduate_staging FROM STDIN WITH (FORMAT CSV, HEADER TRUE, NULL '')",
                        csv_file,
                    )
            else:
                print(
                    f"graduate_staging already has {existing_rows:,} rows "
                    "(skipping CSV copy; pass --reload to rebuild)."
                )

            print("Applying 3NF normalization script (db/02-normalize.sql)...")
            cur.execute(normalize_sql)

            print("\nRow counts:")
            for table in TABLES_TO_VERIFY:
                cur.execute(f"SELECT COUNT(*) FROM {table};")
                print(f"  {table}: {cur.fetchone()[0]:,}")

    print("\nDone. Database is ready for DegreeROI.")
    return 0


def _get_existing_tables(cur) -> list[str]:
    cur.execute(
        """
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name = ANY(%s);
        """,
        (TABLES_TO_VERIFY,),
    )
    return [row[0] for row in cur.fetchall()]


if __name__ == "__main__":
    raise SystemExit(main())
