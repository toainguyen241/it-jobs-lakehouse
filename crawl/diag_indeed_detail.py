from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from playwright.async_api import async_playwright

# Selectors currently used by crawl/pages/indeed_job_detail_page.py
CURRENT_SELECTORS = {
    "title": "[data-testid='jobsearch-JobInfoHeader-title']",
    "company": "[data-testid='inlineHeader-companyName']",
    "location": "[data-testid='inlineHeader-companyLocation']",
    "description": "#jobDescriptionText",
    "salary": "#salaryInfoAndJobType",
    "job_type": "[data-testid='vjJobDetails-test']",
}

INVENTORY_JS = """() => {
  const uniq = a => [...new Set(a)].sort();
  const keep = /job|title|company|location|salary|description|header|viewjob|detail/i;
  const testids = uniq([...document.querySelectorAll('[data-testid]')]
      .map(e => e.getAttribute('data-testid')));
  const ids = uniq([...document.querySelectorAll('[id]')].map(e => e.id)
      .filter(i => keep.test(i)));
  const heads = [...document.querySelectorAll('h1,h2')].slice(0, 6).map(e => ({
      tag: e.tagName, testid: e.getAttribute('data-testid'), id: e.id || null,
      text: (e.innerText || '').trim().slice(0, 80)}));
  return {
    testid_total: testids.length,
    testids_relevant: testids.filter(t => keep.test(t)),
    ids_relevant: ids,
    headings: heads,
    title_tag: document.title,
  };
}"""


# Candidates taken from the first diagnostic output (new "viewjob pane" layout).
PROBE_JS = """() => {
  const clip = (s, n) => (s || '').replace(/\\s+/g, ' ').trim().slice(0, n);
  const path = el => {
    const out = [];
    for (let p = el.parentElement; p && out.length < 4; p = p.parentElement) {
      const tag = p.getAttribute('data-testid') || (p.id ? '#' + p.id : null);
      if (tag) out.push(tag);
    }
    return out;
  };
  const describe = el => el && ({
    tag: el.tagName, id: el.id || null, testid: el.getAttribute('data-testid'),
    text_len: (el.innerText || '').trim().length, text_head: clip(el.innerText, 100),
    ancestors: path(el),
  });
  const candidates = [
    "[data-testid='vj-job-title']", "[data-testid='vj-job-title-compact']",
    "[data-testid='company-name']", "[data-testid='text-location']",
    "[data-testid='structured-job-summary']", "[data-testid='viewjob-job-content']",
    "[data-testid='viewjob-main-content']", "[data-testid='vj-job-description-heading']",
    "[data-testid='desktop-job-header']", "[data-testid='company-info-title-row']",
    "[data-testid='company-info-metadata']", "#jobsearch-ViewjobPaneWrapper",
    "[data-testid='jobsearch-ViewjobPaneWrapper']",
    "[data-testid~='salary-snippet-container']",
  ];
  const probes = {};
  for (const sel of candidates) {
    const nodes = document.querySelectorAll(sel);
    probes[sel] = { count: nodes.length, first: describe(nodes[0]) || null };
  }
  const root = document.querySelector("[data-testid='viewjob-job-content']")
      || document.querySelector("[data-testid='viewjob-main-content']");
  const bulk = [];
  if (root) {
    for (const el of root.querySelectorAll('*')) {
      const len = (el.innerText || '').trim().length;
      if (len < 150) continue;
      const deeper = [...el.children].some(
          c => (c.innerText || '').trim().length >= 0.9 * len);
      if (!deeper) bulk.push(describe(el));
    }
    bulk.sort((a, b) => b.text_len - a.text_len);
  }
  const money = [];
  if (root) {
    for (const el of root.querySelectorAll('*')) {
      const t = (el.innerText || '').trim();
      if (t.length > 0 && t.length < 80 && /(vn[dđ]|\\u20ab|tri\\u1ec7u|usd|\\$)/i.test(t)
          && ![...el.children].some(c => /(vn[dđ]|\\u20ab|tri\\u1ec7u|usd|\\$)/i.test(c.innerText || ''))) {
        money.push(describe(el));
      }
    }
  }
  return { probes, description_candidates: bulk.slice(0, 4), salary_candidates: money.slice(0, 3) };
}"""


async def counts(page) -> dict[str, int]:
    return {
        name: await page.locator(selector).count()
        for name, selector in CURRENT_SELECTORS.items()
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--state", default="crawl/storage_state/indeed_state.json")
    parser.add_argument("--channel", default="chrome", help="'' = bundled chromium")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument(
        "--no-inventory", action="store_true", help="skip the long inventory dump"
    )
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
    else:
        print(f"[diag] khong thay {state}; chay khong co session")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            channel=args.channel or None,
            headless=args.headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            context = await browser.new_context(**options)
            page = await context.new_page()
            response = await page.goto(
                args.url, wait_until="domcontentloaded", timeout=60_000
            )
            await page.wait_for_timeout(1_500)  # same wait as the crawler
            print("[diag] status:", response.status if response else None)
            if response:
                headers = await response.all_headers()
                keys = ("server", "cf-mitigated", "content-type")
                print("[diag] headers:", {k: headers.get(k) for k in keys})
            print("[diag] final_url:", page.url)
            print("[diag] after 1.5s (crawler timing):", json.dumps(await counts(page)))

            try:
                await page.wait_for_selector(
                    CURRENT_SELECTORS["description"], timeout=15_000
                )
                print("[diag] #jobDescriptionText appeared within 15s -> SLOW render")
            except Exception:  # noqa: BLE001
                print(
                    "[diag] #jobDescriptionText still missing after 15s -> SELECTOR/LAYOUT"
                )
            print("[diag] after 15s:", json.dumps(await counts(page)))

            print("[diag] probe (new pane layout candidates):")
            probe = await page.evaluate(PROBE_JS)
            print(json.dumps(probe, ensure_ascii=False, indent=2))
            if not args.no_inventory:
                inventory = await page.evaluate(INVENTORY_JS)
                print("[diag] inventory:")
                print(json.dumps(inventory, ensure_ascii=False, indent=2))
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
