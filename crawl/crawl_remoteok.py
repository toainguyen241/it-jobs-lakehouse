"""Crawl public IT jobs from the requested Remote OK feed."""

import argparse
import asyncio

from src.crawl_runner import crawl


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-refresh", action="store_true")
    args = parser.parse_args()
    args.source = "remoteok"
    args.max_pages = None
    args.known_pages_stop = 1
    args.headed = False
    args.check_session_only = False
    return args


if __name__ == "__main__":
    asyncio.run(crawl(parse_args()))
