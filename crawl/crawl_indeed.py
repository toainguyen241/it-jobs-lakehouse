"""Run the authenticated Indeed crawler and write Parquet."""

import argparse
import asyncio

from src.crawl_runner import crawl
from src.scrapers.errors import CrawlCompletenessError


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Crawl IT jobs from Indeed")
    page_group = parser.add_mutually_exclusive_group()
    page_group.add_argument("--max-pages", type=int, default=3)
    page_group.add_argument(
        "--all-pages",
        action="store_true",
        help="Crawl den khi Indeed het pagination hoac bat dau lap job IDs.",
    )
    parser.add_argument("--known-pages-stop", type=int, default=3)
    parser.add_argument("--full-refresh", action="store_true")
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Bat buoc cho Indeed vi website chan headless browser.",
    )
    parser.add_argument("--check-session-only", action="store_true")
    args = parser.parse_args()
    if args.all_pages:
        args.max_pages = None
    args.source = "indeed"
    return args


if __name__ == "__main__":
    cli_args = parse_args()
    if cli_args.max_pages is not None and cli_args.max_pages < 1:
        raise SystemExit("--max-pages phai lon hon hoac bang 1")
    if cli_args.known_pages_stop < 1:
        raise SystemExit("--known-pages-stop phai lon hon hoac bang 1")
    if not cli_args.headed:
        raise SystemExit(
            "Indeed chan headless browser; hay chay lai voi --headed. "
            "Nguon nay khong duoc dat vao Airflow cho den khi headless on dinh."
        )
    try:
        asyncio.run(crawl(cli_args))
    except (CrawlCompletenessError, PermissionError) as exc:
        raise SystemExit(f"[indeed] {exc}") from None
