"""Re-run the fixed crawler filters over rejected_audit.csv (title only, no skills).

Usage: uv run python -m crawl.scripts.verify_it_filter_fix crawl/audit/rejected_audit.csv
Read-only. Shows which rejected jobs the fixed filters would now keep ("rescue set").
"""

from __future__ import annotations

import sys

import pandas as pd

from crawl.indeed_it_filter import classify_indeed_it_job
from crawl.scripts._stdio import force_utf8_stdio
from crawl.topdev_it_filter import (
    IT_TITLE_PATTERN,
    NON_IT_TITLE_PATTERN,
    classify_topdev_it_job,
)


def keep_by_title(source: str, title: str) -> tuple[bool, str]:
    """Title-only decision; ambiguous titles need the description, so they stay rejected."""
    if source == "indeed":
        return classify_indeed_it_job(title, "", [])
    if source == "topdev":
        return classify_topdev_it_job(title)
    if IT_TITLE_PATTERN.search(title) and not NON_IT_TITLE_PATTERN.search(title):
        return True, "legacy_it_title"
    return False, "no_strong_it_title"


def main(path: str) -> None:
    frame = pd.read_csv(path, encoding="utf-8-sig").fillna("")
    frame = frame[frame["title"] != ""]
    results = [keep_by_title(r.source_name, r.title) for r in frame.itertuples()]  # type: ignore
    frame["keep"] = [r[0] for r in results]
    frame["rule"] = [r[1] for r in results]
    print(frame.groupby("source_name")["keep"].agg(rejected="size", would_keep="sum"))
    for row in frame[frame["keep"]].sort_values(["source_name", "title"]).itertuples():
        print(
            f"{row.source_name[:6]:<6} | {row.job_id_nk[:8]} | {row.title[:70]} | {row.rule}"  # type: ignore
        )


if __name__ == "__main__":
    force_utf8_stdio()
    main(sys.argv[1])
