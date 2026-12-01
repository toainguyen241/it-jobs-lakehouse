from __future__ import annotations

import argparse
from collections import Counter

import psycopg2
import pyarrow as pa
from deltalake import DeltaTable, write_deltalake

from crawl.topdev_it_filter import classify_topdev_it_job
from src.config import get_minio_config, get_postgres_config


def load_postgres_rows() -> list[tuple[str, dict]]:
    config = get_postgres_config()
    with psycopg2.connect(config.dsn) as connection, connection.cursor() as cursor:
        cursor.execute(
            """
                select job_id_nk, payload
                from bronze.raw_jobs_crawled
                where source_name = 'topdev'
                order by job_id_nk
                """
        )
        return cursor.fetchall()


def classify_rows(rows: list[tuple[str, dict]]) -> tuple[set[str], set[str], Counter]:
    keep_ids: set[str] = set()
    delete_ids: set[str] = set()
    reasons: Counter = Counter()

    for job_id, payload in rows:
        keep, reason = classify_topdev_it_job(
            payload.get("job_title"),
            payload.get("skills"),
        )
        reasons[reason] += 1
        (keep_ids if keep else delete_ids).add(job_id)

    return keep_ids, delete_ids, reasons


def print_preview(
    rows: list[tuple[str, dict]], keep_ids: set[str], reasons: Counter
) -> None:
    print(f"TopDev total: {len(rows):,}")
    print(f"Keep IT:      {len(keep_ids):,}")
    print(f"Delete non-IT:{len(rows) - len(keep_ids):,}")
    print(f"Rules:        {dict(sorted(reasons.items()))}")

    for keep_value, label in [(True, "KEEP examples"), (False, "DELETE examples")]:
        print(f"\n{label}:")
        shown = 0
        for job_id, payload in rows:
            if (job_id in keep_ids) != keep_value:
                continue
            print(f"- {payload.get('job_title')} | {payload.get('skills')}")
            shown += 1
            if shown == 20:
                break


def apply_cleanup(keep_ids: set[str], delete_ids: set[str], vacuum: bool) -> None:
    minio = get_minio_config()
    table_uri = minio.table_uri("bronze/topdev")
    delta = DeltaTable(table_uri, storage_options=minio.storage_options)
    delta_frame = delta.to_pyarrow_table().to_pandas()
    delta_ids = set(delta_frame["job_id_nk"].astype(str))

    expected_ids = keep_ids | delete_ids
    if delta_ids != expected_ids:
        missing_delta = expected_ids - delta_ids
        missing_postgres = delta_ids - expected_ids
        raise RuntimeError(
            "Delta/Postgres TopDev keys differ; aborting cleanup. "
            f"missing_delta={len(missing_delta)}, missing_postgres={len(missing_postgres)}"
        )

    kept_frame = delta_frame[delta_frame["job_id_nk"].astype(str).isin(keep_ids)].copy()
    write_deltalake(
        table_uri,
        pa.Table.from_pandas(kept_frame, preserve_index=False),
        mode="overwrite",
        storage_options=minio.storage_options,
    )

    refreshed = DeltaTable(table_uri, storage_options=minio.storage_options)
    if refreshed.to_pyarrow_table().num_rows != len(keep_ids):
        raise RuntimeError(
            "Delta verification failed after overwrite; PostgreSQL was not changed."
        )

    config = get_postgres_config()
    with psycopg2.connect(config.dsn) as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            delete from bronze.raw_jobs_crawled
            where source_name = 'topdev'
              and job_id_nk = any(%s)
            """,
            (list(delete_ids),),
        )
        if cursor.rowcount != len(delete_ids):
            raise RuntimeError(
                f"PostgreSQL deleted {cursor.rowcount} rows, expected {len(delete_ids)}."
            )

    if vacuum:
        refreshed.vacuum(
            retention_hours=0,
            dry_run=False,
            enforce_retention_duration=False,
            full=True,
        )

    print(f"Cleanup complete: kept={len(keep_ids):,}, deleted={len(delete_ids):,}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Apply deletion; default is dry-run."
    )
    parser.add_argument(
        "--list-kept", action="store_true", help="Print every title classified as IT."
    )
    parser.add_argument(
        "--vacuum",
        action="store_true",
        help="Physically remove obsolete Delta files after successful cleanup.",
    )
    args = parser.parse_args()

    rows = load_postgres_rows()
    keep_ids, delete_ids, reasons = classify_rows(rows)
    print_preview(rows, keep_ids, reasons)
    if args.list_kept:
        print("\nALL KEEP TITLES:")
        for job_id, payload in rows:
            if job_id in keep_ids:
                print(f"- {payload.get('job_title')}")

    if not args.apply:
        print("\nDry-run only. Re-run with --apply after reviewing the preview.")
        return
    if not keep_ids or not delete_ids:
        raise RuntimeError(
            "Classifier produced an empty keep/delete set; refusing destructive cleanup."
        )

    apply_cleanup(keep_ids, delete_ids, args.vacuum)


if __name__ == "__main__":
    main()
