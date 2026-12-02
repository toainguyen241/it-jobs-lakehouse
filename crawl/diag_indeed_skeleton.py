from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

PANE = "[data-testid='viewjob-main-content']"
TITLE = "[data-testid='vj-job-title']"

SKELETON_JS = """(paneSelector) => {
  const root = document.querySelector(paneSelector);
  if (!root) return null;
  const lines = [];
  const clip = (s, n) => (s || '').replace(/\\s+/g, ' ').trim().slice(0, n);
  const skip = new Set(['STYLE', 'SCRIPT', 'svg', 'SVG', 'PATH', 'path', 'NOSCRIPT']);
  const walk = (el, depth) => {
    if (lines.length >= 130 || skip.has(el.tagName)) return;
    const text = (el.innerText || '').trim();
    if (!text) return;
    const testid = el.getAttribute('data-testid');
    let label = el.tagName.toLowerCase();
    if (testid) label += '[testid=' + testid + ']';
    if (el.id) label += '#' + el.id;
    if (el.tagName === 'A') {
      const href = el.getAttribute('href') || '';
      label += '[href=' + href.split('?')[0].slice(0, 30) + ']';
    }
    const big = text.length > 300;
    lines.push('  '.repeat(depth) + label + ' len=' + text.length
        + ' "' + clip(text, big ? 30 : 60) + '"');
    if (depth < 7 && !(big && depth >= 4)) {
      for (const child of el.children) walk(child, depth + 1);
    }
  };
  walk(root, 0);
  return lines;
}"""


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urls", nargs="+")
    parser.add_argument("--state", default="crawl/storage_state/indeed_state.json")
    parser.add_argument("--channel", default="chrome", help="'' = bundled chromium")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    options: dict = {
        "viewport": {"width": 1280, "height": 900},
        "locale": "en-US",
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
        ),
    }
    state = Path(args.state)
    if state.is_file():
        options["storage_state"] = str(state)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            channel=args.channel or None,
            headless=args.headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            context = await browser.new_context(**options)
            page = await context.new_page()
            for url in args.urls:
                print(f"\n===== {url}")
                response = await page.goto(
                    url, wait_until="domcontentloaded", timeout=60_000
                )
                headers = await response.all_headers() if response else {}
                print(
                    "[diag] status:",
                    response.status if response else None,
                    "| cf-mitigated:",
                    headers.get("cf-mitigated"),
                )
                try:
                    await page.wait_for_selector(TITLE, timeout=20_000)
                    print("[diag] vj-job-title appeared")
                except Exception:  # noqa: BLE001
                    print("[diag] vj-job-title NOT found within 20s")
                await page.wait_for_timeout(1_500)
                lines = await page.evaluate(SKELETON_JS, PANE)
                if not lines:
                    print("[diag] pane not found")
                    continue
                print("\n".join(lines))
                await page.wait_for_timeout(4_000)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
