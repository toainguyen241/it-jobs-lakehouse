from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

import psycopg2

from crawl.scripts._stdio import force_utf8_stdio
from src.config import get_postgres_config
from src.it_job_filter import classify_it_job

QUERY = """
    SELECT source_name, job_id_nk, scraped_at,
           payload ->> 'job_title', payload -> 'skills', payload ->> 'industry'
    FROM bronze.raw_jobs_crawled
"""


def reclassify(rows):
    """rows: (source, job_id_nk, scraped_at, title, skills, industry) tuples.
    Returns (total_by_source, rejected) where rejected = rows the filter drops."""
    total: Counter = Counter()
    rejected: list[tuple] = []
    for source, job_id, scraped_at, title, skills, industry in rows:
        total[source] += 1
        keep, reason = classify_it_job(title, skills, industry)
        if not keep:
            rejected.append((source, job_id, scraped_at, title, reason))
    return total, rejected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=80, help="rows printed")
    args = parser.parse_args()

    conn = psycopg2.connect(get_postgres_config().dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(QUERY)
            rows = cur.fetchall()
    finally:
        conn.close()

    total, rejected = reclassify(rows)
    by_source = Counter(r[0] for r in rejected)
    print(f"Bronze rows: {sum(total.values())} | filter would reject: {len(rejected)}")
    for source in sorted(total):
        print(
            f"  {source:<16} total={total[source]:<6} would_reject={by_source[source]}"
        )
    print("\nTop reasons:")
    for reason, count in Counter(r[4] for r in rejected).most_common(12):
        print(f"  {count:>4}  {reason}")
    print(
        f"\nFirst {args.limit} rows (source | job_id_nk | scraped_at | title | reason):"
    )
    for source, job_id, scraped_at, title, reason in sorted(rejected)[: args.limit]:
        print(
            f"  {source} | {job_id} | {str(scraped_at)[:10]} | {(title or '')[:60]} | {reason}"
        )
    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with args.csv.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                ["source_name", "job_id_nk", "scraped_at", "title", "reason"]
            )
            writer.writerows(rejected)
        print(f"\nSaved {len(rejected)} rows to {args.csv}")
    return 0


if __name__ == "__main__":
    force_utf8_stdio()
    sys.exit(main())
