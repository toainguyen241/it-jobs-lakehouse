"""Read-only audit: find IT jobs that the pipeline rejected as non-IT (false negatives).

Maintenance tool for the manual crawlers. Run from the project root:

    uv run python -m crawl.scripts.audit_rejected_it_jobs        # summary + suspects
    uv run python -m crawl.scripts.audit_rejected_it_jobs --csv crawl/audit/rejected_audit.csv

Where the evidence comes from:
  * bronze.crawl_job_state, status = 'rejected' (one row per rejected job).
      - crawler-level reject: reason = "<title> (<filter reason>)"        -> title recovered
      - loader-level reject : reason = "preload_non_it:<filter reason>"   -> title NOT stored
  * data/raw/<source>/jobs_*.parquet: the full rows the loader saw, so loader-level
    rejects get their title, skills and industry back (if the file still exists).

It only SELECTs from Postgres and reads Parquet. It never writes to Postgres,
MinIO or the state table.

Priority of a rejected job (how likely it is a real IT job):
  high    the title itself matches a strong IT title pattern
  medium  the current loader filter would KEEP it (title + skills + industry)
  low     both checks agree it is non-IT
  unknown no title could be recovered (cannot be audited without re-fetching job_url)
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
import psycopg2

from crawl.scripts._stdio import force_utf8_stdio
from src.config import get_postgres_config
from src.it_job_filter import IT_TITLE_PATTERN, classify_it_job

PROJECT_ROOT = Path(__file__).resolve().parents[2]
AUDIT_DIR = PROJECT_ROOT / "crawl" / "audit"

STATE_QUERY = """
    SELECT source_name, job_id_nk, job_url, reason, first_seen_at
    FROM bronze.crawl_job_state
    WHERE status = 'rejected'
"""

# Crawler-level reason: "<title> (<filter reason>)"; the title itself may contain
# parentheses, so only the LAST group is the filter reason.
CRAWLER_REASON = re.compile(r"^(?P<title>.+) \((?P<why>[^()]*)\)$", re.DOTALL)
PRELOAD_PREFIX = "preload_non_it:"
PRIORITY_ORDER = {"high": 0, "medium": 1, "unknown": 2, "low": 3}


def load_parquet_index(root: Path) -> dict[tuple[str, str], dict]:
    """(source_name, job_id_nk) -> title/skills/industry from the raw Parquet files."""
    index: dict[tuple[str, str], dict] = {}
    columns = ["job_id_nk", "source_name", "job_title", "skills", "industry"]
    for path in sorted(root.glob("*/jobs_*.parquet")):
        frame = pd.read_parquet(path, columns=columns)
        for record in frame.to_dict("records"):
            # Files are sorted by timestamp, so a later crawl overwrites an earlier one.
            index[(record["source_name"], str(record["job_id_nk"]))] = record
    return index


def audit_row(row: tuple, parquet_index: dict) -> dict:
    source, job_id, url, reason, first_seen = row
    reason = reason or ""
    title = skills = industry = None
    if reason.startswith(PRELOAD_PREFIX):
        origin, why = "loader", reason[len(PRELOAD_PREFIX) :]
        record = parquet_index.get((source, str(job_id)))
        if record is not None:
            title = record["job_title"]
            skills = record["skills"]
            industry = record["industry"]
    else:
        origin, why = "crawler", reason
        match = CRAWLER_REASON.match(reason)
        if match:
            title, why = match["title"], match["why"]

    if not title:
        priority, hint = "unknown", "no title recovered"
    elif IT_TITLE_PATTERN.search(title):
        priority, hint = "high", "strong IT title pattern"
    else:
        keep, loader_reason = classify_it_job(title, skills, industry)
        if keep:
            priority, hint = "medium", f"loader filter keeps it: {loader_reason}"
        else:
            priority, hint = "low", f"loader filter agrees: {loader_reason}"

    return {
        "priority": priority,
        "source_name": source,
        "job_id_nk": job_id,
        "title": title or "",
        "origin": origin,
        "reject_reason": why,
        "hint": hint,
        "job_url": url or "",
        "first_seen_at": str(first_seen)[:10],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=None)
    parser.add_argument(
        "--parquet-dir", type=Path, default=PROJECT_ROOT / "data" / "raw"
    )
    parser.add_argument("--limit", type=int, default=60, help="suspect rows printed")
    args = parser.parse_args()

    conn = psycopg2.connect(get_postgres_config().dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(STATE_QUERY)
            state_rows = cur.fetchall()
    finally:
        conn.close()

    parquet_index = load_parquet_index(args.parquet_dir)
    audited = [audit_row(row, parquet_index) for row in state_rows]
    audited.sort(
        key=lambda r: (PRIORITY_ORDER[r["priority"]], r["source_name"], r["title"])
    )

    print(f"Rejected jobs in state table: {len(audited)}")
    print(f"Parquet rows indexed from {args.parquet_dir}: {len(parquet_index)}")
    sources = sorted({r["source_name"] for r in audited})
    print("\nPriority by source (high/medium = review these first):")
    for source in sources:
        counts = Counter(r["priority"] for r in audited if r["source_name"] == source)
        print(
            f"  {source:<16} high={counts['high']:<4} medium={counts['medium']:<4} "
            f"unknown={counts['unknown']:<4} low={counts['low']:<4}"
        )
    print("\nTop filter reasons among rejected jobs:")
    for why, count in Counter(r["reject_reason"] for r in audited).most_common(10):
        print(f"  {count:>5}  {why}")

    suspects = [r for r in audited if r["priority"] in {"high", "medium"}]
    print(f"\nSuspects (high+medium): {len(suspects)}; first {args.limit}:")
    print("  priority | source | job_id_nk | title | reject_reason")
    for r in suspects[: args.limit]:
        print(
            f"  {r['priority']:<8} | {r['source_name']} | {r['job_id_nk']} | "
            f"{r['title'][:60]} | {r['reject_reason']}"
        )

    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with args.csv.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=[*audited[0].keys(), "review"])
            writer.writeheader()
            for r in audited:
                writer.writerow({**r, "review": ""})
        print(
            f"\nSaved {len(audited)} rows to {args.csv} (fill column 'review' with IT / NOT_IT)"
        )
    return 0


if __name__ == "__main__":
    force_utf8_stdio()
    sys.exit(main())
