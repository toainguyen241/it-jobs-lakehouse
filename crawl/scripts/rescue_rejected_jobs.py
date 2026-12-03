"""Rescue clearly-IT jobs wrongly rejected: delete their 'rejected' rows in bronze.crawl_job_state.

Dry-run by default. The next incremental crawl re-fetches a rescued job only if it is still
listed on the pages that crawl visits, and the fixed crawler/loader filters re-validate it.

    uv run python -m crawl.scripts.rescue_rejected_jobs            # dry-run, prints the rescue set
    uv run python -m crawl.scripts.rescue_rejected_jobs --apply    # backup CSV, then delete the rows

Only status = 'rejected' rows are touched, and rows with reason 'manual purge...' are never
rescued (those were removed on purpose).
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import psycopg2

from crawl.scripts._stdio import force_utf8_stdio
from crawl.scripts.audit_rejected_it_jobs import (
    STATE_QUERY,
    audit_row,
    load_parquet_index,
)
from crawl.topdev_it_filter import fold_title
from src.config import get_postgres_config

PROJECT_ROOT = Path(__file__).resolve().parents[2]
AUDIT_DIR = PROJECT_ROOT / "crawl" / "audit"

# Clear IT roles only (accent-folded, lower-case title). Ambiguous ones such as plain
# "Technical Support" are NOT here: they need the job description to decide.
CLEAR_IT = re.compile(
    r"\b(?:help ?desk|service desk|desktop support|computer (?:user )?support|"
    r"application support|production support|"
    r"systems? (?:\([a-z ]+\) )?(?:administrator|admin|engineer|analyst)|"
    r"network (?:administrator|admin|engineer)|noc|penetration test(?:er|ing)|"
    r"(?:mobile|web|game|software|qa|manual|automation)(?: (?:app|web))*[ /]*tester|"
    r"mobile game qa|information technology|ky thuat vien may tinh|"
    r"nhan vien it|it (?:systems? )?(?:administrator|supervisor)|an ninh thong tin|"
    r"(?:java|python|golang|ruby|php|node\.?js|react|angular|\.net|c\+\+|c#|kotlin|swift"
    r"|scala|rust) (?:software )?(?:engineer|developer|programmer))\b"
)
NOT_IT_CONTEXT = re.compile(
    r"\b(?:sales|kinh doanh|recruit\w*|head ?hunter|accounting|billing|customer service|"
    r"cham soc khach hang|trainer|finance|hotel|khach san|resort|interpreter|video editor|"
    r"hospitality)\b"
)


# ICT / ITSM are judged by the Indeed filter only (the TopDev gate does not accept them, and
# TopDev has non-IT titles such as warranty call centres ending in "ICT").
INDEED_ONLY_IT = re.compile(r"\b(?:ict|itsm)\b")
EDUCATION_CONTEXT = re.compile(
    r"\b(?:academic|teacher|lecturer|tutor|programmes?|giao vien|giang vien)\b"
)


def is_clear_it(title: str, source: str = "") -> bool:
    folded = fold_title(title)
    if NOT_IT_CONTEXT.search(folded):
        return False
    if CLEAR_IT.search(folded):
        return True
    return (
        source == "indeed"
        and bool(INDEED_ONLY_IT.search(folded))
        and not EDUCATION_CONTEXT.search(folded)
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--parquet-dir", type=Path, default=PROJECT_ROOT / "data" / "raw"
    )
    parser.add_argument("--backup", type=Path, default=None)
    parser.add_argument(
        "--from-csv",
        type=Path,
        default=None,
        help="rescue exactly the (source_name, job_id_nk) rows in this CSV "
        "(optional 'title' column); skips the title heuristics",
    )
    args = parser.parse_args()

    conn = psycopg2.connect(get_postgres_config().dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(STATE_QUERY)
            rows = cur.fetchall()
        selected = []
        if args.from_csv:
            wanted = pd.read_csv(args.from_csv, encoding="utf-8-sig").fillna("")
            titles = {
                (r.source_name, str(r.job_id_nk)): str(getattr(r, "title", ""))
                for r in wanted.itertuples()
            }
            for row in rows:
                key = (row[0], str(row[1]))
                if key in titles and not (row[3] or "").startswith("manual purge"):
                    audited = {
                        "source_name": row[0],
                        "job_id_nk": str(row[1]),
                        "title": titles[key],
                    }
                    selected.append((audited, row))
            missing = len(titles) - len(selected)
            if missing:
                print(f"Note: {missing} CSV rows are not 'rejected' in state; skipped.")
        else:
            index = load_parquet_index(args.parquet_dir)
            for row in rows:
                if (row[3] or "").startswith("manual purge"):
                    continue
                audited = audit_row(row, index)
                if audited["title"] and is_clear_it(
                    audited["title"], audited["source_name"]
                ):
                    selected.append((audited, row))

        print(
            f"Rejected rows: {len(rows)}; rescue set (clear IT titles): {len(selected)}"
        )
        for audited, _ in sorted(
            selected, key=lambda x: (x[0]["source_name"], x[0]["title"])
        ):
            print(
                f"  {audited['source_name']:<14} {audited['job_id_nk'][:10]:<10} {audited['title'][:70]}"
            )
        if not args.apply:
            print("\nDry-run only. Re-run with --apply to delete these state rows.")
            return 0
        if not selected:
            return 0

        backup = args.backup or (
            AUDIT_DIR / f"rescue_backup_{datetime.now():%Y%m%d_%H%M%S}.csv"  # noqa: DTZ005
        )
        backup.parent.mkdir(parents=True, exist_ok=True)
        with backup.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                ["source_name", "job_id_nk", "job_url", "reason", "first_seen_at"]
            )
            writer.writerows(row for _, row in selected)
        keys = tuple((r[0], str(r[1])) for _, r in selected)
        with conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM bronze.crawl_job_state "
                "WHERE status = 'rejected' AND (source_name, job_id_nk) IN %s",
                (keys,),
            )
            print(
                f"\nBackup: {backup}; deleted {cur.rowcount} state rows (expected {len(keys)})."
            )
            if cur.rowcount != len(keys):
                raise RuntimeError("row count mismatch; transaction rolled back")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    force_utf8_stdio()
    sys.exit(main())
