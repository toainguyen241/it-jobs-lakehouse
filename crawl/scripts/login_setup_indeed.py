"""Log in to Indeed manually and save the Playwright storage state.

Run from the project root: uv run python -m crawl.scripts.login_setup_indeed

This script does not read or store usernames/passwords. The user logs in manually,
handles any CAPTCHA/OTP prompts within the Chrome window, and then presses Enter
to save the session.
"""

import asyncio
from pathlib import Path

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATE_DIR = PROJECT_ROOT / "crawl" / "storage_state"
PROFILE_DIR = PROJECT_ROOT / "crawl" / "tmp" / "indeed_chrome_profile"
STATE_PATH = STATE_DIR / "indeed_state.json"

SEARCH_URL = "https://jobs.vn.indeed.com/q-it-jobs.html?vjk=9244ad44f38e948c"

CHALLENGE_MARKERS = (
    "additional verification required",
    "verify you are human",
    "security check",
    "captcha",
    "access denied",
)


async def goto_page(page, url: str) -> None:
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    except PlaywrightTimeoutError:
        print("[!] Indeed tai cham; tiep tuc voi noi dung da render.")


async def login_and_save() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as playwright:
        try:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=PROFILE_DIR,
                channel="chrome",
                headless=False,
                args=["--disable-blink-features=AutomationControlled"],
                viewport={"width": 1366, "height": 768},
            )
        except PlaywrightError:
            try:
                print("[!] Khong mo duoc Google Chrome; thu Playwright Chromium...")
                context = await playwright.chromium.launch_persistent_context(
                    user_data_dir=PROFILE_DIR,
                    headless=False,
                    args=["--disable-blink-features=AutomationControlled"],
                    viewport={"width": 1366, "height": 768},
                )
            except PlaywrightError as exc:
                raise RuntimeError(
                    "Khong mo duoc browser. Hay cai Chrome hoac chay "
                    "`uv run playwright install chromium`, sau do thu lai."
                ) from exc

        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await goto_page(page, SEARCH_URL)

            print("\n==========================================")
            print(f"[*] Da mo Indeed: {SEARCH_URL}")
            print("[*] Hay dang nhap thu cong trong cua so Chrome.")
            print("[*] Tu xu ly captcha/OTP neu Indeed yeu cau.")
            print("[*] Khong dong cua so Chrome truoc khi session duoc luu.")
            print("==========================================")

            while True:
                await asyncio.to_thread(
                    input,
                    "\n>>> Khi da dang nhap va thay danh sach job, nhan ENTER...\n",
                )

                if "indeed.com" not in page.url:
                    await goto_page(page, SEARCH_URL)

                body_text = (await page.locator("body").inner_text()).lower()
                challenge = next(
                    (marker for marker in CHALLENGE_MARKERS if marker in body_text),
                    None,
                )
                if challenge:
                    print(f"[!] Chua luu: trang van hien challenge ({challenge}).")
                    continue

                cookies = await context.cookies()
                indeed_cookies = [
                    cookie
                    for cookie in cookies
                    if "indeed.com" in cookie.get("domain", "")
                ]
                if not indeed_cookies:
                    print("[!] Chua luu: khong tim thay cookie Indeed.")
                    continue

                await context.storage_state(path=STATE_PATH, indexed_db=True)
                print(f"[+] Da luu session Indeed vao: {STATE_PATH}")
                print(f"[+] So cookie Indeed da luu: {len(indeed_cookies)}")
                break
        finally:
            await context.close()


if __name__ == "__main__":
    asyncio.run(login_and_save())
