"""Remove specific non-IT jobs from Bronze (Postgres + Delta) and mark them rejected.

Dry-run by default. Nothing is changed unless --apply is passed.

    uv run python -m crawl.scripts.purge_bronze_ids --source indeed --ids-file crawl/audit/purge_ids.txt
    uv run python -m crawl.scripts.purge_bronze_ids --source indeed --ids-file crawl/audit/purge_ids.txt --apply

What --apply does for each job_id_nk (idempotent, safe to re-run):
  1. Delta  s3://.../bronze/<source>   DELETE rows with these ids
  2. Postgres bronze.raw_jobs_crawled  DELETE rows with these ids
  3. Postgres bronze.crawl_job_state   upsert status='rejected' so the crawler
     does not fetch them again
Steps 2-3 run in one transaction. Delta is deleted first, so a failure leaves
Postgres untouched and a re-run finishes the job.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import psycopg2

from crawl.scripts._stdio import force_utf8_stdio

ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,200}$")
REASON = "manual purge: non-IT title found in Bronze audit"


def read_ids(path: Path) -> list[str]:
    ids: list[str] = []
    for line in path.read_text(
        encoding="utf-8-sig"
    ).splitlines():  # utf-8-sig: PowerShell adds a BOM
        value = line.split("#", 1)[0].strip()
        if not value:
            continue
        if not ID_PATTERN.match(value):
            raise ValueError(f"job_id_nk khong hop le: {value!r}")
        if value not in ids:
            ids.append(value)
    return ids


def delta_predicate(source: str, ids: list[str]) -> str:
    quoted = ", ".join(f"'{value}'" for value in ids)  # ids are regex-validated
    return f"source_name = '{source}' AND job_id_nk IN ({quoted})"


def count_postgres(cur, source: str, ids: list[str]) -> tuple[int, int]:
    cur.execute(
        "SELECT count(*) FROM bronze.raw_jobs_crawled "
        "WHERE source_name = %s AND job_id_nk = ANY(%s)",
        (source, ids),
    )
    rows = cur.fetchone()[0]
    cur.execute(
        "SELECT count(*) FROM bronze.crawl_job_state "
        "WHERE source_name = %s AND job_id_nk = ANY(%s)",
        (source, ids),
    )
    return rows, cur.fetchone()[0]


def count_in_delta(delta_table, ids: list[str]) -> int:
    """Count matching rows in Python: pyarrow filters fail on string_view columns."""
    wanted = set(ids)
    column = delta_table.to_pyarrow_table(columns=["job_id_nk"]).column("job_id_nk")
    return sum(1 for value in column.to_pylist() if value in wanted)


def purge(dsn, delta_uri, storage_options, source, ids, apply):
    from deltalake import DeltaTable

    delta_table = DeltaTable(delta_uri, storage_options=storage_options)
    predicate = delta_predicate(source, ids)
    in_delta = count_in_delta(delta_table, ids)

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            pg_rows, state_rows = count_postgres(cur, source, ids)
        print(
            f"ids requested={len(ids)} | delta rows={in_delta} | "
            f"postgres rows={pg_rows} | state rows={state_rows}"
        )
        if not apply:
            print("DRY-RUN: khong thay doi gi. Them --apply de thuc thi.")
            return
        deleted = delta_table.delete(predicate)
        print(f"Delta deleted: {deleted.get('num_deleted_rows')}")
        with conn:  # noqa: SIM117
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM bronze.raw_jobs_crawled "
                    "WHERE source_name = %s AND job_id_nk = ANY(%s)",
                    (source, ids),
                )
                print(f"Postgres raw_jobs_crawled deleted: {cur.rowcount}")
                cur.execute(
                    """
                    INSERT INTO bronze.crawl_job_state
                        (source_name, job_id_nk, status, reason, attempts)
                    SELECT %s, id, 'rejected', %s, 0 FROM unnest(%s::text[]) AS id
                    ON CONFLICT (source_name, job_id_nk) DO UPDATE
                    SET status = 'rejected', reason = EXCLUDED.reason, last_seen_at = now()
                    """,
                    (source, REASON, ids),
                )
                print(f"Postgres crawl_job_state upserted: {cur.rowcount}")
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--ids-file", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    from src.config import get_minio_config, get_postgres_config

    ids = read_ids(args.ids_file)
    if not ids:
        print("Khong co id nao.")
        return 1
    minio = get_minio_config()
    purge(
        get_postgres_config().dsn,
        minio.table_uri(f"bronze/{args.source}"),
        minio.storage_options,
        args.source,
        ids,
        args.apply,
    )
    return 0


if __name__ == "__main__":
    force_utf8_stdio()
    sys.exit(main())
