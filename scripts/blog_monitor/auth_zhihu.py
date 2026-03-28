#!/usr/bin/env python3
"""Authenticate with Zhihu via QR code and export cookies.

Usage:
    python auth_zhihu.py

This script:
1. Opens a visible browser window
2. Navigates to Zhihu QR code login page
3. Waits for user to scan the QR code with Zhihu app
4. Detects successful login
5. Keeps the browser open so fetch_zhihu_article.py can reuse it

Output: JSON to stdout. Logs to stderr.
"""

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

WORKSPACE = Path(__file__).resolve().parents[2]
COOKIES_OUTPUT = WORKSPACE / "data" / "blog_monitor" / "cookies.json"
AUTH_COOKIE_NAMES = {"z_c0", "d_c0", "q_c1"}


def eprint(*args: Any, **kwargs: Any) -> None:
    print(*args, file=sys.stderr, **kwargs)


def build_success_output(cookie_count: int, auth_found: list[str]) -> dict:
    return {
        "ok": True,
        "cookies_exported": str(COOKIES_OUTPUT),
        "cookie_count": cookie_count,
        "auth_cookies_found": auth_found,
    }


def build_failure_output(code: str, message: str) -> dict:
    return {
        "ok": False,
        "error": {
            "code": code,
            "message": message,
        },
    }


def main() -> None:
    eprint("=" * 60)
    eprint("Zhihu QR Code Authentication")
    eprint("=" * 60)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        output = build_failure_output("BROWSER_ERROR", "Playwright is not installed.")
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    # Use fixed profile directory
    zhihu_profile_dir = str(WORKSPACE / "data" / "blog_monitor" / "zhihu_auth_profile")
    os.makedirs(zhihu_profile_dir, exist_ok=True)

    cdp_port = 9226

    browser = None
    try:
        with sync_playwright() as p:
            import subprocess
            import urllib.request

            eprint("[info] Launching Chrome...")

            chrome_exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            proc = subprocess.Popen([
                chrome_exe,
                f"--remote-debugging-port={cdp_port}",
                f"--user-data-dir={zhihu_profile_dir}",
                "--profile-directory=Default",
                "--no-first-run",
                "--disable-features=TranslateUI",
                "--disable-blink-features=AutomationControlled",
                "--disable-extensions",
                "--disable-session-crashed-bubble",
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            # Wait for Chrome
            ws_url = None
            for _ in range(20):
                time.sleep(1)
                try:
                    resp = urllib.request.urlopen(f"http://localhost:{cdp_port}/json/version", timeout=2)
                    if resp.status == 200:
                        cdp_info = json.loads(resp.read().decode())
                        ws_url = cdp_info.get("webSocketDebuggerUrl")
                        break
                except Exception:
                    continue
            else:
                proc.terminate()
                output = build_failure_output("BROWSER_ERROR", "Chrome did not start")
                print(json.dumps(output, ensure_ascii=False))
                sys.exit(0)

            eprint(f"[info] Chrome ready on port {cdp_port}")

            # Connect via CDP
            browser = p.chromium.connect_over_cdp(ws_url)
            context = browser.new_context(
                viewport={"width": 400, "height": 700},
                locale="zh-CN",
            )
            page = context.new_page()

            # Navigate to Zhihu login page
            eprint("[info] Navigating to Zhihu login page...")
            page.goto("https://www.zhihu.com/signin", timeout=30000)
            page.wait_for_load_state("domcontentloaded", timeout=15000)

            # Switch to QR code tab
            try:
                qr_tab = page.wait_for_selector(
                    ".SignFlow-tab:nth-child(2), .SignFlow-tab:has-text('扫码')",
                    timeout=5000
                )
                if qr_tab:
                    qr_tab.click()
                    eprint("[info] Switched to QR code tab")
            except Exception:
                eprint("[info] Already on QR code tab or no tab found")

            # Wait for QR code
            try:
                page.wait_for_selector(
                    ".SignFlow-QRCode, .QRCode, img[src*='qrcode']",
                    timeout=10000
                )
                eprint("[info] QR code displayed")
            except Exception:
                eprint("[warn] Could not confirm QR code visibility, proceeding anyway...")

            eprint("")
            eprint("=" * 60)
            eprint("  PLEASE SCAN THE QR CODE WITH YOUR ZHIHU APP")
            eprint("  The browser window should be visible.")
            eprint("  Keep this browser OPEN for article fetching.")
            eprint("  Timeout: 300 seconds (5 minutes)")
            eprint("=" * 60)
            eprint("")

            # Wait for login (5 minutes)
            login_success = False
            for i in range(300):
                time.sleep(1)

                current_url = page.url

                # Check for verification/captcha page
                try:
                    captcha = page.query_selector(".Captcha, .verify, [class*='captcha'], [class*='verify']")
                    if captcha:
                        eprint(f"[info] Verification page detected, waiting for completion... ({i}s)")
                        # Wait a bit more after captcha appears
                        page.wait_for_timeout(2000)
                        continue
                except Exception:
                    pass

                # Check for SMS/phone verification
                try:
                    sms_verify = page.query_selector(".PhoneVerification, .SMSVerification, [class*='sms']")
                    if sms_verify:
                        eprint(f"[info] SMS verification detected, waiting... ({i}s)")
                        page.wait_for_timeout(2000)
                        continue
                except Exception:
                    pass

                # If we're still on signin page, keep waiting
                if "signin" in current_url:
                    continue

                # Check for successful login indicators
                try:
                    user_indicator = page.query_selector(
                        "[data-za-detail-view-element_name='User'], "
                        ".AppHeader-profile, "
                        ".TopMenuContent-profile"
                    )
                    if user_indicator:
                        eprint("[info] Detected user indicator - login successful!")
                        login_success = True
                        break
                except Exception:
                    pass

                # Check for auth cookies
                try:
                    cookies = context.cookies()
                    auth_found = [c["name"] for c in cookies if c["name"] in AUTH_COOKIE_NAMES]
                    if auth_found and len(auth_found) >= 2:  # Need at least 2 auth cookies
                        eprint(f"[info] Auth cookies found: {auth_found}")
                        login_success = True
                        break
                except Exception:
                    pass

                # URL changed away from signin - might be logged in
                if current_url != "https://www.zhihu.com/signin":
                    eprint(f"[info] URL changed to: {current_url}")
                    # Wait a bit to see if we stay on this page (might be verification)
                    page.wait_for_timeout(3000)
                    # Check if URL changed again (might go through verification)
                    if page.url != current_url:
                        current_url = page.url
                        eprint(f"[info] URL changed again to: {current_url}")

                    # If we're not on signin page, consider it success
                    if "signin" not in page.url:
                        login_success = True
                        break

                if i > 0 and i % 10 == 0:
                    eprint(f"[info] Still waiting... ({i}s elapsed)")

            if not login_success:
                output = build_failure_output(
                    "AUTH_TIMEOUT",
                    "Login timeout - no QR code scan detected within 300 seconds"
                )
                print(json.dumps(output, ensure_ascii=False))
                browser.close()
                sys.exit(0)

            # Wait a moment for any post-login redirects
            page.wait_for_timeout(3000)

            # Get cookies
            eprint("[info] Login detected, exporting cookies...")
            all_cookies = context.cookies()
            zhihu_cookies = [c for c in all_cookies if "zhihu" in c.get("domain", "").lower()]
            found_auth = [c["name"] for c in zhihu_cookies if c["name"] in AUTH_COOKIE_NAMES]

            # Save cookies
            COOKIES_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
            with open(COOKIES_OUTPUT, "w", encoding="utf-8") as f:
                json.dump(zhihu_cookies, f, ensure_ascii=False, indent=2)

            eprint(f"[ok] Saved {len(zhihu_cookies)} cookies to {COOKIES_OUTPUT}")
            eprint(f"[ok] Auth cookies: {found_auth}")
            eprint("")
            eprint("=" * 60)
            eprint("  LOGIN SUCCESSFUL!")
            eprint("  Keep this browser window OPEN.")
            eprint("  Run fetch_zhihu_article.py in another terminal.")
            eprint("  Close this browser when done.")
            eprint("=" * 60)

            # Keep browser open
            print(json.dumps(build_success_output(
                cookie_count=len(zhihu_cookies),
                auth_found=found_auth,
            ), ensure_ascii=False))

            # Wait for user to close or Ctrl+C
            try:
                while browser.isConnected():
                    time.sleep(1)
            except KeyboardInterrupt:
                eprint("[info] Interrupted")
            finally:
                browser.close()

    except KeyboardInterrupt:
        eprint("[info] Interrupted by user")
        if browser:
            browser.close()
        sys.exit(1)
    except Exception as exc:
        import traceback
        traceback.print_exc(file=sys.stderr)
        output = build_failure_output("BROWSER_ERROR", str(exc))
        print(json.dumps(output, ensure_ascii=False))
        if browser:
            browser.close()
        sys.exit(0)


if __name__ == "__main__":
    main()
