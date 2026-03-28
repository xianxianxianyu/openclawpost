#!/usr/bin/env python3
"""Check a Zhihu user's posts page for new articles.

Usage:
    python check_zhihu_posts.py --source-id zhihu_mu_zi_jing_posts

Output: JSON to stdout. Logs to stderr.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

WORKSPACE = Path(__file__).resolve().parents[2]

DEFAULT_SOURCES_FILE = WORKSPACE / "data" / "blog_monitor" / "sources.json"
DEFAULT_STATE_FILE = WORKSPACE / "data" / "blog_monitor" / "state.json"
DEFAULT_ARTIFACTS_DIR = WORKSPACE / "artifacts" / "blog_monitor"

# CSS selectors for Zhihu posts page — ordered by preference
CARD_SELECTORS = [
    "div.List-item",
    "div.Card.SearchResult-Card",
    "div.ContentItem",
    "article",
]

LINK_SELECTORS = [
    "a[data-za-detail-view-element_name='Title']",
    "h2 a",
    "a.ContentItem-title",
    "a[href*='zhuanlan.zhihu.com']",
    "a[href*='/p/']",
]

TITLE_SELECTORS = [
    "h2",
    "[itemprop='headline']",
]

TIME_SELECTORS = [
    "span.ContentItem-time",
    "time",
    "[itemprop='datePublished']",
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def now_iso() -> str:
    """Return current time as ISO-8601 with +08:00 timezone."""
    from datetime import timedelta
    tz = timezone(timedelta(hours=8))
    return datetime.now(tz).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def timestamp_dir() -> str:
    """Return a filesystem-safe timestamp for debug directories."""
    return datetime.now().strftime("%Y-%m-%dT%H-%M-%S")


def eprint(*args: Any, **kwargs: Any) -> None:
    """Print to stderr."""
    print(*args, file=sys.stderr, **kwargs)


def _extract_url_token(source_url: str) -> str:
    """Extract the Zhihu urlToken from a profile URL.

    e.g. https://www.zhihu.com/people/mu-zi-jing-50-13/posts -> mu-zi-jing-50-13
    """
    import re
    m = re.search(r"/people/([^/?#]+)", source_url)
    if m:
        return m.group(1)
    return ""


# ---------------------------------------------------------------------------
# Config & State
# ---------------------------------------------------------------------------

def load_sources(path: Path) -> dict:
    """Load sources.json. Returns {"sources": []} if file missing."""
    if not path.exists():
        return {"sources": []}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_state(path: Path) -> dict:
    """Load state.json. Returns {"sources": {}} if file missing."""
    if not path.exists():
        return {"sources": {}}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_state(path: Path, state: dict) -> None:
    """Persist state.json atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")


def get_source_by_id(sources: dict, source_id: str) -> dict | None:
    """Find a source entry by id. Returns None if not found."""
    for s in sources.get("sources", []):
        if s.get("id") == source_id:
            return s
    return None


def load_cookies(path: Path) -> list[dict]:
    """Load cookies from a JSON file for authentication.

    Expected format: list of cookie dicts with name/value/domain/path fields.
    Returns empty list if file missing.
    """
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return data
    return []


# ---------------------------------------------------------------------------
# Playwright fetching
# ---------------------------------------------------------------------------

def fetch_post_candidates_with_playwright(
    source_url: str,
    headless: bool = True,
    cookies: list[dict] | None = None,
) -> tuple[list[dict], str | None, str | None]:
    """Visit a Zhihu posts page and extract post candidates.

    Strategy:
      1. Try DOM extraction first (selector-based)
      2. Fall back to in-page API call via page.evaluate(fetch(...))

    Returns:
        (candidates, html_content, error_message)
        If error_message is set, candidates may be empty.
    """
    import os
    import re
    from playwright.sync_api import sync_playwright

    try:
        from playwright_stealth import stealth_sync
        has_stealth = True
    except ImportError:
        has_stealth = False

    candidates: list[dict] = []
    html_content: str | None = None
    error_message: str | None = None
    chrome_proc = None  # track subprocess for cleanup

    try:
        with sync_playwright() as p:
            launch_args = ["--disable-blink-features=AutomationControlled"]

            # Strategy: use a dedicated Chrome profile for monitoring
            # This avoids conflict with user's already-running Chrome
            workspace_chrome_data = str(WORKSPACE / "data" / "blog_monitor" / "chrome_profile")
            os.makedirs(workspace_chrome_data, exist_ok=True)

            # First, try to connect to an existing Chrome with remote debugging
            cdp_port = 9222
            browser = None
            chrome_proc = None
            use_cdp = False

            try:
                browser = p.chromium.connect_over_cdp(f"http://localhost:{cdp_port}")
                context = browser.contexts[0] if browser.contexts else browser.new_context()
                page = context.new_page()
                use_cdp = True
                eprint("[info] connected to existing Chrome with remote debugging")
            except Exception:
                # Fall back to launching a new Chrome with dedicated profile
                eprint("[info] no existing Chrome debug port found, launching dedicated Chrome...")
                import subprocess
                chrome_exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
                proc = subprocess.Popen([
                    chrome_exe,
                    f"--remote-debugging-port={cdp_port}",
                    f"--user-data-dir={workspace_chrome_data}",
                    "--profile-directory=Default",
                    "--no-first-run",
                    "--disable-features=TranslateUI",
                    "--disable-blink-features=AutomationControlled",
                    "--disable-extensions",
                    source_url,
                ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                chrome_proc = proc

                # Wait for Chrome to start
                import time
                import urllib.request
                for _ in range(20):
                    time.sleep(1)
                    try:
                        resp = urllib.request.urlopen(f"http://localhost:{cdp_port}/json/version")
                        if resp.status == 200:
                            break
                    except Exception:
                        continue
                else:
                    proc.terminate()
                    error_message = "PLAYWRIGHT_ERROR: Chrome CDP did not become available"
                    return candidates, html_content, error_message

                eprint(f"[info] Chrome CDP available on port {cdp_port}")

                # Get WebSocket URL from Chrome's CDP endpoint
                import json as _json
                try:
                    resp = urllib.request.urlopen(f"http://localhost:{cdp_port}/json/version")
                    cdp_info = _json.loads(resp.read().decode())
                    ws_url = cdp_info.get("webSocketDebuggerUrl")
                    eprint(f"[info] WebSocket URL: {ws_url[:50]}...")
                except Exception as exc:
                    proc.terminate()
                    error_message = f"PLAYWRIGHT_ERROR: Could not get CDP WebSocket URL: {exc}"
                    return candidates, html_content, error_message

                browser = p.chromium.connect_over_cdp(ws_url)
                context = browser.contexts[0] if browser.contexts else browser.new_context()
                page = context.new_page()

            if has_stealth:
                try:
                    stealth_sync(page)
                except Exception:
                    pass

            # Inject cookies if provided
            if cookies:
                context.add_cookies(cookies)
                eprint(f"[info] injected {len(cookies)} cookies")

            response = page.goto(source_url, timeout=30000, wait_until="domcontentloaded")

            http_status = response.status if response else 0
            eprint(f"[info] HTTP status: {http_status}")

            # Wait for navigation to settle
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                eprint("[warn] networkidle timeout, proceeding anyway")

            page.wait_for_timeout(3000)

            try:
                html_content = page.content()
            except Exception as exc:
                error_message = f"PAGE_CONTENT_ERROR: {exc}"
                _cleanup_chrome(browser, chrome_proc, not use_cdp and chrome_proc is not None)
                return candidates, html_content, error_message

            # --- Strategy 1: DOM selector extraction ---
            card_container = None
            for sel in CARD_SELECTORS:
                found = page.query_selector_all(sel)
                if found:
                    card_container = found
                    eprint(f"[selector] card matched: {sel} ({len(found)} items)")
                    break

            if card_container:
                for card in card_container:
                    item = _extract_from_card(card)
                    if item and item.get("url"):
                        candidates.append(item)
                eprint(f"[strategy1] DOM extraction: {len(candidates)} candidates")
                _cleanup_chrome(browser, chrome_proc, not use_cdp and chrome_proc is not None)
                return candidates, html_content, error_message

            # --- Strategy 2: In-page API fallback ---
            eprint("[strategy2] DOM failed, trying in-page API fetch...")
            url_token = _extract_url_token(source_url)

            api_url = f"https://www.zhihu.com/api/v4/members/{url_token}/articles?limit=20&offset=0"
            api_result = page.evaluate(
                """async (url) => {
                    try {
                        const resp = await fetch(url, { credentials: 'include' });
                        const text = await resp.text();
                        return { ok: resp.ok, status: resp.status, body: text };
                    } catch(e) {
                        return { ok: false, status: 0, body: e.message };
                    }
                }""",
                api_url,
            )

            eprint(f"[strategy2] API status: {api_result.get('status')}")
            if api_result.get("ok"):
                try:
                    api_data = json.loads(api_result["body"])
                    for art in api_data.get("data", []):
                        created = art.get("created_time", 0)
                        pub_at = ""
                        if created:
                            from datetime import datetime as _dt
                            pub_at = _dt.fromtimestamp(
                                created, tz=timezone(timedelta(hours=8))
                            ).strftime("%Y-%m-%dT%H:%M:%S+08:00")
                        candidates.append({
                            "title": (art.get("title") or "").strip(),
                            "url": (art.get("url") or "").strip(),
                            "published_at": pub_at,
                        })
                    eprint(f"[strategy2] API extraction: {len(candidates)} candidates")
                except json.JSONDecodeError:
                    eprint(f"[strategy2] API response not JSON")
            else:
                eprint(f"[strategy2] API returned non-OK: {api_result.get('status')}")

            if not candidates:
                if http_status >= 400:
                    error_message = f"HTTP_ERROR: HTTP {http_status} and no posts extracted (DOM + API both failed)"
                else:
                    error_message = "SELECTOR_MISMATCH: Could not extract any posts via DOM or API"

            _cleanup_chrome(browser, chrome_proc, chrome_proc is not None)

    except Exception as exc:
        error_message = f"PLAYWRIGHT_ERROR: {exc}"
        eprint(f"[error] {error_message}")
        traceback.print_exc(file=sys.stderr)

    return candidates, html_content, error_message


def _cleanup_chrome(browser: Any, proc: Any, is_cdp: bool) -> None:
    """Close browser and optionally terminate the Chrome subprocess."""
    try:
        browser.close()
    except Exception:
        pass
    if is_cdp and proc is not None:
        try:
            proc.terminate()
        except Exception:
            pass


def _extract_from_card(card: Any) -> dict | None:
    """Extract title, url, published_at from a single card element."""
    title = ""
    url = ""
    published_at = ""

    # Extract link and title
    for sel in LINK_SELECTORS:
        link_el = card.query_selector(sel)
        if link_el:
            href = link_el.get_attribute("href") or ""
            url = _normalize_url(href)
            title = (link_el.inner_text() or "").strip()
            if url:
                break

    # Fallback: try title selectors separately
    if not title:
        for sel in TITLE_SELECTORS:
            title_el = card.query_selector(sel)
            if title_el:
                title = (title_el.inner_text() or "").strip()
                if title:
                    break

    # Extract time
    for sel in TIME_SELECTORS:
        time_el = card.query_selector(sel)
        if time_el:
            published_at = (time_el.get_attribute("datetime")
                            or time_el.inner_text() or "").strip()
            if published_at:
                break

    if not url:
        return None

    return {
        "title": title,
        "url": url,
        "published_at": published_at,
    }


def _normalize_url(href: str) -> str:
    """Normalize a Zhihu URL to its canonical form."""
    href = href.strip()
    if not href:
        return ""
    # Relative URL → absolute
    if href.startswith("/"):
        href = urljoin("https://www.zhihu.com", href)
    # Remove query params and fragments for dedupe
    if "?" in href:
        href = href.split("?")[0]
    if "#" in href:
        href = href.split("#")[0]
    return href


# ---------------------------------------------------------------------------
# Normalization & dedupe
# ---------------------------------------------------------------------------

def normalize_candidate(item: dict, source_url: str) -> dict:
    """Normalize a single candidate item."""
    title = (item.get("title") or "").strip()
    url = _normalize_url(item.get("url") or "")
    published_at = (item.get("published_at") or "").strip()

    return {
        "title": title,
        "url": url,
        "published_at": published_at,
        "source_url": source_url,
    }


def compute_new_items(
    candidates: list[dict],
    state_items: list[dict],
) -> list[dict]:
    """Compare candidates against state to find new items.

    Dedupe by canonical_url. Fallback: title + published_at.
    """
    seen_urls = set()
    seen_title_time = set()

    for s in state_items:
        u = s.get("url", "").strip()
        if u:
            seen_urls.add(u)
        t = (s.get("title", "").strip(), s.get("published_at", "").strip())
        if t[0] and t[1]:
            seen_title_time.add(t)

    new_items: list[dict] = []
    deduped_urls: set[str] = set()

    for c in candidates:
        url = c.get("url", "").strip()
        title = c.get("title", "").strip()
        pub = c.get("published_at", "").strip()

        # Skip duplicates within the same page
        if url in deduped_urls:
            continue
        deduped_urls.add(url)

        # Check if new
        is_new = url not in seen_urls
        if not is_new and title and pub:
            is_new = (title, pub) not in seen_title_time

        if is_new:
            new_items.append(c)

    return new_items


# ---------------------------------------------------------------------------
# Debug artifacts
# ---------------------------------------------------------------------------

def write_debug_artifacts(
    artifacts_dir: Path,
    source_id: str,
    html_content: str | None,
    error_code: str,
    error_message: str,
    source_url: str,
    selector_strategy: str = "playwright",
) -> str:
    """Save debug files to a timestamped directory.

    Returns the debug directory path.
    """
    debug_dir = artifacts_dir / source_id / timestamp_dir()
    debug_dir.mkdir(parents=True, exist_ok=True)

    if html_content:
        (debug_dir / "page.html").write_text(html_content, encoding="utf-8")

    meta = {
        "source_id": source_id,
        "source_url": source_url,
        "checked_at": now_iso(),
        "error_code": error_code,
        "error_message": error_message,
        "selector_strategy": selector_strategy,
    }
    (debug_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (debug_dir / "error.json").write_text(
        json.dumps({"code": error_code, "message": error_message}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Attempt screenshot — best effort, with stealth
    try:
        from playwright.sync_api import sync_playwright
        try:
            from playwright_stealth import stealth_sync as _stealth
        except ImportError:
            _stealth = None
        with sync_playwright() as p:
            _launch_args = ["--disable-blink-features=AutomationControlled"]
            try:
                browser = p.chromium.launch(channel="chrome", headless=True, args=_launch_args)
            except Exception:
                browser = p.chromium.launch(headless=True, args=_launch_args)
            ctx = browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1440, "height": 900},
                locale="zh-CN",
            )
            page = ctx.new_page()
            if _stealth:
                _stealth(page)
            page.goto(source_url, timeout=15000, wait_until="domcontentloaded")
            page.wait_for_timeout(3000)
            page.screenshot(path=str(debug_dir / "screenshot.png"), full_page=False)
            browser.close()
    except Exception as exc:
        eprint(f"[debug] screenshot failed: {exc}")

    rel = debug_dir.relative_to(artifacts_dir.parent.parent)
    return str(rel).replace("\\", "/")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def build_success_output(
    source_id: str,
    current_count: int,
    new_count: int,
    new_items: list[dict],
) -> dict:
    return {
        "source_id": source_id,
        "ok": True,
        "checked_at": now_iso(),
        "current_count": current_count,
        "new_count": new_count,
        "new_items": new_items,
    }


def build_failure_output(
    source_id: str,
    error_code: str,
    error_message: str,
    debug_dir: str | None = None,
) -> dict:
    result: dict[str, Any] = {
        "source_id": source_id,
        "ok": False,
        "checked_at": now_iso(),
        "error": {
            "code": error_code,
            "message": error_message,
        },
    }
    if debug_dir:
        result["debug_dir"] = debug_dir
    return result


def main() -> None:
    # Fix UTF-8 encoding on Windows
    import sys
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Check Zhihu posts page for new articles")
    parser.add_argument("--source-id", required=True, help="Source ID from sources.json")
    parser.add_argument("--sources-file", default=str(DEFAULT_SOURCES_FILE), help="Path to sources.json")
    parser.add_argument("--state-file", default=str(DEFAULT_STATE_FILE), help="Path to state.json")
    parser.add_argument("--artifacts-dir", default=str(DEFAULT_ARTIFACTS_DIR), help="Path to artifacts directory")
    parser.add_argument("--headless", default="true", help="Run browser headless (true/false)")
    parser.add_argument("--cookies-file", default=str(WORKSPACE / "data" / "blog_monitor" / "cookies.json"),
                        help="Path to cookies JSON file for authentication")
    args = parser.parse_args()

    source_id: str = args.source_id
    sources_path = Path(args.sources_file)
    state_path = Path(args.state_file)
    artifacts_path = Path(args.artifacts_dir)
    cookies_path = Path(args.cookies_file)
    headless = args.headless.lower() != "false"

    # --- Load config ---
    try:
        sources = load_sources(sources_path)
    except Exception as exc:
        output = build_failure_output(source_id, "CONFIG_ERROR", f"Failed to load sources: {exc}")
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    source = get_source_by_id(sources, source_id)
    if not source:
        output = build_failure_output(source_id, "SOURCE_NOT_FOUND", f"No source with id '{source_id}'")
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    source_url = source["url"]

    # --- Load state ---
    try:
        state = load_state(state_path)
    except Exception as exc:
        eprint(f"[warn] failed to load state: {exc}")
        state = {"sources": {}}

    source_state = state.get("sources", {}).get(source_id, {})
    seen_items = source_state.get("seen_items", [])

    # --- Load cookies ---
    cookies = load_cookies(cookies_path)
    if cookies:
        eprint(f"[info] loaded {len(cookies)} cookies from {cookies_path}")
    else:
        eprint(f"[warn] no cookies found at {cookies_path} — page access may be blocked")

    # --- Fetch page ---
    candidates, html_content, error_message = fetch_post_candidates_with_playwright(
        source_url, headless=headless, cookies=cookies
    )

    if error_message:
        # Determine error code
        if "SELECTOR_MISMATCH" in error_message:
            error_code = "SELECTOR_MISMATCH"
        elif "HTTP" in error_message:
            error_code = "HTTP_ERROR"
        else:
            error_code = "PLAYWRIGHT_ERROR"

        debug_dir = write_debug_artifacts(
            artifacts_path, source_id, html_content,
            error_code, error_message, source_url,
        )
        output = build_failure_output(source_id, error_code, error_message, debug_dir)
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    # --- Normalize candidates ---
    normalized = [normalize_candidate(c, source_url) for c in candidates]
    # Filter out items without a valid URL
    normalized = [c for c in normalized if c.get("url")]

    # --- Compute new items ---
    new_items = compute_new_items(normalized, seen_items)

    # --- Update state (only on success) ---
    updated_seen = list(seen_items)
    existing_urls = {s.get("url") for s in updated_seen}
    for item in new_items:
        if item["url"] not in existing_urls:
            entry = {
                "title": item["title"],
                "url": item["url"],
                "published_at": item.get("published_at", ""),
                "first_seen_at": now_iso(),
            }
            updated_seen.append(entry)
            existing_urls.add(item["url"])

    state.setdefault("sources", {})[source_id] = {
        "seen_items": updated_seen,
        "last_checked_at": now_iso(),
    }

    try:
        save_state(state_path, state)
    except Exception as exc:
        eprint(f"[warn] failed to save state: {exc}")

    # --- Output ---
    output = build_success_output(
        source_id=source_id,
        current_count=len(normalized),
        new_count=len(new_items),
        new_items=new_items,
    )
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Last-resort: ensure stdout is valid JSON even on unexpected errors
        error_output = {
            "source_id": "unknown",
            "ok": False,
            "checked_at": now_iso(),
            "error": {
                "code": "UNHANDLED_EXCEPTION",
                "message": str(exc),
            },
        }
        print(json.dumps(error_output, ensure_ascii=False))
        sys.exit(0)
