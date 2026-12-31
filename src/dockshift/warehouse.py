"""Build validated observation and decision tables in one transaction."""

import json
from pathlib import Path

import duckdb

from .bronze import verify

SQL = Path(__file__).with_name("sql")


def build(db: duckdb.DuckDBPyConnection, manifest: Path) -> dict:
    paths = verify(manifest)
    months = [item["month"] for item in json.loads(manifest.read_bytes())]
    db.execute("BEGIN")
    try:
        parse = (SQL / "parse.sql").read_text()
        db.execute(parse, {"files": [str(p) for p in paths]})
        db.execute((SQL / "silver.sql").read_text())
        if db.execute("SELECT 1 FROM silver GROUP BY seen,id HAVING count(*)>1 LIMIT 1").fetchone():
            raise ValueError("Duplicate station timestamp")
        if db.execute("SELECT 1 FROM silver WHERE seen IS NULL OR id IS NULL LIMIT 1").fetchone():
            raise ValueError("Invalid station identity")
        dispositions = dict(
            db.execute("SELECT disposition,count(*) FROM silver GROUP BY 1").fetchall()
        )
        raw = sum(dispositions.values())
        invalid = dispositions.get("invalid", 0)
        if not raw or invalid / raw > 0.005:
            raise ValueError("Observation quality budget exceeded")
        partitions = db.execute("""SELECT strftime(seen,'%Y-%m') AS month_key,
          count(DISTINCT seen::DATE),count(DISTINCT id) FROM silver WHERE disposition='eligible'
          GROUP BY 1 ORDER BY 1""").fetchall()
        if [r[0] for r in partitions] != months or any(r[1] < 24 or r[2] < 50 for r in partitions):
            raise ValueError(f"Monthly coverage check failed {partitions}")
        db.execute((SQL / "gold.sql").read_text())
        total, labeled, ticks, n, first, last, age = (
            db.execute("""SELECT count(*),count(future_bikes),
           count(distinct tick), count(distinct id),min(tick),max(tick),max(age_s) FROM gold""").fetchone()
        )
        if not total or labeled / total < 0.9 or age > 600:
            raise ValueError("Incomplete decision panel")
        db.execute("CREATE OR REPLACE TABLE lineage AS SELECT ? AS manifest", [manifest.stem])
        db.execute("DROP TABLE parsed")
        db.execute("COMMIT")
        return {
            "source_rows": raw,
            "quarantined": invalid,
            "closed": dispositions.get("closed", 0),
            "panel_rows": total,
            "labeled": labeled,
            "ticks": ticks,
            "stations": n,
            "first": first.isoformat(),
            "last": last.isoformat(),
            "monthly_coverage": partitions,
        }
    except BaseException:
        db.execute("ROLLBACK")
        raise
