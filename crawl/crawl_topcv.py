"""Run the session-free TopCV crawler and write Parquet to data/raw/topcv."""

import argparse
import asyncio

from src.crawl_runner import crawl
from src.scrapers.errors import CrawlCompletenessError


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Crawl IT jobs from TopCV")
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument(
        "--known-pages-stop",
        type=int,
        default=3,
        help="Early-stop after N consecutive pages containing only known jobs.",
    )
    parser.add_argument("--full-refresh", action="store_true")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--check-session-only", action="store_true")
    args = parser.parse_args()
    args.source = "topcv"
    return args


if __name__ == "__main__":
    cli_args = parse_args()
    if cli_args.max_pages is not None and cli_args.max_pages < 1:
        raise SystemExit("--max-pages phai lon hon hoac bang 1")
    if cli_args.known_pages_stop < 1:
        raise SystemExit("--known-pages-stop phai lon hon hoac bang 1")
    try:
        asyncio.run(crawl(cli_args))
    except CrawlCompletenessError as exc:
        raise SystemExit(f"[completeness] {exc}") from None
