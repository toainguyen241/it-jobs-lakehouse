"""Log in to TopDev manually and save the Playwright storage state."""

import asyncio
import re
from pathlib import Path

from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATE_DIR = PROJECT_ROOT / "crawl" / "storage_state"
STATE_DIR.mkdir(exist_ok=True)
PROFILE_DIR = PROJECT_ROOT / "crawl" / "tmp" / "topdev_chrome_profile"
PROFILE_DIR.mkdir(parents=True, exist_ok=True)

LOGIN_URL = "https://topdev.vn/job-seeker/login"
SEARCH_URL = "https://topdev.vn/viec-lam/tim-kiem"

SALARY_PATTERN = re.compile(
    r"(?:\d[\d.,]*\s*(?:VND|USD)(?:\s+to\s+\d[\d.,]*\s*(?:VND|USD))?"
    r"|Negotiable|Thương lượng)",
    re.IGNORECASE,
)


async def goto_topdev(page, url: str) -> None:
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    except PlaywrightTimeoutError:
        print("[!] TopDev tai cham; tiep tuc voi noi dung da render.")


async def login_topdev_with_real_chrome() -> None:
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR,
            channel="chrome",
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
            viewport={"width": 1280, "height": 720},
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await goto_topdev(page, LOGIN_URL)

        print("\n==========================================")
        print(f"[*] Dang nhap ung vien tai: {LOGIN_URL}")
        print(f"[*] Sau dang nhap, mo trang: {SEARCH_URL}")
        print("[*] Chi luu session khi danh sach job da hien salary that.")
        print("==========================================")

        while True:
            await asyncio.to_thread(
                input,
                "\n>>> Khi danh sach job da hien salary, nhan ENTER de kiem tra...\n",
            )
            if "/viec-lam/tim-kiem" not in page.url:
                await goto_topdev(page, SEARCH_URL)

            body_text = await page.locator("body").inner_text()
            login_prompts = page.get_by_text("Login to view salary", exact=True)
            salaries = list(dict.fromkeys(SALARY_PATTERN.findall(body_text)))

            if await login_prompts.count():
                print("[!] Chua luu: danh sach van hien 'Login to view salary'.")
                continue
            if not salaries:
                print("[!] Chua luu: chua tim thay salary VND/USD/Thuong luong.")
                continue

            print(f"[+] Session hop le; salary mau: {salaries[:3]}")
            break

        state_path = STATE_DIR / "topdev_state.json"
        await context.storage_state(path=str(state_path), indexed_db=True)
        print(f"[+] Da luu session TopDev vao: {state_path}")
        await context.close()


if __name__ == "__main__":
    asyncio.run(login_topdev_with_real_chrome())
