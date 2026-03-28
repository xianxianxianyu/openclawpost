#!/usr/bin/env python3
"""Fetch a Zhihu article and save as Markdown.

Usage:
    python fetch_zhihu_article.py --url https://zhuanlan.zhihu.com/p/xxxxx
    python fetch_zhihu_article.py --url xxx --output-dir articles/

Output: JSON to stdout. Logs to stderr.
"""

import argparse
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

WORKSPACE = Path(__file__).resolve().parents[2]
DEFAULT_ARTICLES_DIR = WORKSPACE / "articles"
DEFAULT_COOKIES_FILE = WORKSPACE / "data" / "blog_monitor" / "cookies.json"

# Selectors for article page elements
TITLE_SELECTORS = ["h1.Post-Title", "h1.Title", "h1[class*='Title']", "div.Post-Header h1"]
AUTHOR_SELECTORS = ["span.AuthorInfo-name", "a.AuthorInfo-name", "span.UserLink-name", "a.UserLink-name"]
CONTENT_SELECTORS = ["div.Post-RichText", "div.RichText", "div[data-pid]", "article.Post-Content"]
DATE_SELECTORS = ["time[data-date]", "time[itemprop='datePublished']", "span[data-date]"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def eprint(*args: Any, **kwargs: Any) -> None:
    print(*args, file=sys.stderr, **kwargs)


def now_iso() -> str:
    tz = timezone(timedelta(hours=8))
    return datetime.now(tz).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]', '', name)
    name = re.sub(r'\s+', '_', name)
    if len(name) > 100:
        name = name[:100]
    return name.strip('_')


# ---------------------------------------------------------------------------
# Article fetching via Playwright
# ---------------------------------------------------------------------------

def fetch_article_with_playwright(
    url: str,
    cookies: Optional[list[dict]] = None,
    headless: bool = True,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Fetch article HTML by connecting to auth's Chrome and using its session."""
    from playwright.sync_api import sync_playwright
    import urllib.request

    html_content: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    try:
        with sync_playwright() as p:
            cdp_port = 9226  # Auth's Chrome port

            # Connect to existing Chrome from auth
            eprint("[info] Connecting to auth's Chrome...")
            try:
                resp = urllib.request.urlopen(f"http://localhost:{cdp_port}/json/version", timeout=3)
                cdp_info = json.loads(resp.read().decode())
                ws_url = cdp_info.get("webSocketDebuggerUrl")
            except Exception as exc:
                error_message = f"Cannot connect to auth Chrome on port {cdp_port}: {exc}"
                return None, error_code, error_message

            browser = p.chromium.connect_over_cdp(ws_url)

            # Get existing contexts and use the first one (which has the auth session)
            if browser.contexts:
                context = browser.contexts[0]
                eprint(f"[info] Using existing context with {len(context.pages)} pages")
            else:
                context = browser.new_context()
                eprint("[warn] No existing contexts, creating new one")

            # Create new page in this context
            page = context.new_page()

            # Navigate to article
            eprint(f"[info] Fetching: {url}")

            # Navigate to article
            eprint(f"[info] Fetching: {url}")
            try:
                response = page.goto(url, timeout=30000, wait_until="domcontentloaded")
                http_status = response.status if response else 0
                eprint(f"[info] HTTP status: {http_status}")

                if http_status == 403:
                    error_code = "AUTH_ERROR"
                    error_message = "HTTP 403 - cookies may be expired"
                    browser.close()
                    return None, error_code, error_message
                elif http_status != 200:
                    error_code = "HTTP_ERROR"
                    error_message = f"HTTP {http_status}"
                    browser.close()
                    return None, error_code, error_message

            except Exception as exc:
                error_code = "PAGE_ERROR"
                error_message = f"Failed to load page: {exc}"
                browser.close()
                return None, error_code, error_message

            # Wait for content
            page.wait_for_load_state("networkidle", timeout=15000)
            page.wait_for_timeout(2000)

            # Get HTML
            html_content = page.content()
            browser.close()

    except Exception as exc:
        error_code = "PLAYWRIGHT_ERROR"
        error_message = str(exc)
        traceback.print_exc(file=sys.stderr)

    return html_content, error_code, error_message


# ---------------------------------------------------------------------------
# HTML parsing
# ---------------------------------------------------------------------------

def parse_article_html(html: str, url: str) -> dict:
    """Parse article HTML to extract metadata and content."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")

    # Extract title
    title = ""
    for sel in TITLE_SELECTORS:
        elem = soup.select_one(sel)
        if elem:
            title = elem.get_text(strip=True)
            break

    # Extract author
    author = ""
    for sel in AUTHOR_SELECTORS:
        elem = soup.select_one(sel)
        if elem:
            author = elem.get_text(strip=True)
            break

    # Extract date
    published_at = ""
    for sel in DATE_SELECTORS:
        elem = soup.select_one(sel)
        if elem:
            published_at = elem.get_attribute_list("datetime")
            if published_at:
                published_at = published_at[0]
            if not published_at:
                published_at = elem.get_text(strip=True)
            if published_at:
                break

    # Extract content
    content_html = ""
    for sel in CONTENT_SELECTORS:
        elem = soup.select_one(sel)
        if elem:
            content_html = str(elem)
            break

    # Fallback
    if not content_html:
        main_content = soup.select_one("main, article, div[role='main']")
        if main_content:
            content_html = str(main_content)

    # Extract plain text for word count
    content_text = ""
    if content_html:
        content_soup = BeautifulSoup(content_html, "html.parser")
        content_text = content_soup.get_text(separator=" ", strip=True)

    # Fallback for title
    if not title:
        og_title = soup.select_one('meta[property="og:title"]')
        if og_title:
            title = og_title.get("content", "")

    if not title:
        title_tag = soup.select_one("title")
        if title_tag:
            title = title_tag.get_text(strip=True)

    return {
        "title": title or "Untitled",
        "author": author or "Unknown",
        "published_at": published_at or "",
        "content_html": content_html,
        "content_text": content_text,
    }


# ---------------------------------------------------------------------------
# HTML to Markdown conversion
# ---------------------------------------------------------------------------

def download_image(url: str, output_dir: Path, session) -> Optional[str]:
    """Download an image and return the local path."""
    try:
        import hashlib
        url_hash = hashlib.md5(url.encode()).hexdigest()[:12]
        ext = os.path.splitext(url.split("?")[0].split("/")[-1])[1]
        if not ext or len(ext) > 5:
            ext = ".jpg"
        filename = f"{url_hash}{ext}"
        filepath = output_dir / filename

        response = session.get(url, timeout=15)
        if response.status_code == 200:
            filepath.write_bytes(response.content)
            return str(filepath)
    except Exception as exc:
        eprint(f"[warn] Failed to download image {url[:50]}: {exc}")
    return None


def download_images(html: str, output_dir: Path, base_url: str = "") -> tuple[str, list[str]]:
    """Download all images from HTML and replace URLs with local paths."""
    import requests
    from bs4 import BeautifulSoup

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": base_url or "https://www.zhihu.com/",
    })

    downloaded_paths = []
    soup = BeautifulSoup(html, "html.parser")
    img_tags = soup.find_all("img")

    for img in img_tags:
        src = img.get("src") or img.get("data-src") or img.get("data-original")
        if not src:
            continue

        if src.startswith("data:") or src.startswith("file://"):
            continue

        if src.startswith("//"):
            src = "https:" + src
        elif src.startswith("/"):
            src = "https://www.zhihu.com" + src

        local_path = download_image(src, output_dir, session)
        if local_path:
            rel_path = os.path.relpath(local_path, output_dir)
            img["src"] = rel_path
            img["data-local"] = rel_path
            downloaded_paths.append(local_path)

    return str(soup), downloaded_paths


def html_to_markdown(html_content: str, title: str, author: str,
                      published_at: str, source_url: str,
                      output_dir: Path) -> tuple[str, list[str]]:
    """Convert article HTML to Markdown format."""
    import html2text

    # Download images first
    modified_html, img_paths = download_images(html_content, output_dir, source_url)

    # Convert HTML to Markdown using html2text
    h2t = html2text.HTML2Text()
    h2t.body_width = 0  # Don't wrap lines
    h2t.ignore_links = False
    h2t.ignore_images = False
    h2t.ignore_emphasis = False
    md = h2t.handle(modified_html)

    lines = []

    # Frontmatter
    lines.append("---")
    lines.append(f"title: \"{title}\"")
    if author:
        lines.append(f"author: \"{author}\"")
    if published_at:
        lines.append(f"published: \"{published_at}\"")
    lines.append(f"source: \"{source_url}\"")
    lines.append("---")
    lines.append("")

    # Title
    lines.append(f"# {title}")
    lines.append("")
    lines.append(md)
    lines.append("")

    # Attribution
    lines.append("---")
    lines.append("")
    lines.append(f"> 本文由 [知乎用户 {author}](https://www.zhihu.com) 创作。")
    lines.append(f"> 首发于 [知乎]({source_url})。")
    lines.append("> 采用 [知乎协议](https://www.zhihu.com/terms/zhihu-agreement) 进行许可。")

    return "\n".join(lines), img_paths


# ---------------------------------------------------------------------------
# Output builders
# ---------------------------------------------------------------------------

def build_success_output(
    file_path: str,
    title: str,
    author: str,
    word_count: int,
    image_count: int,
) -> dict:
    return {
        "ok": True,
        "file": file_path,
        "title": title,
        "author": author,
        "word_count": word_count,
        "image_count": image_count,
        "checked_at": now_iso(),
    }


def build_failure_output(code: str, message: str) -> dict:
    return {
        "ok": False,
        "error": {"code": code, "message": message},
        "checked_at": now_iso(),
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Fetch a Zhihu article and save as Markdown")
    parser.add_argument("--url", required=True, help="Zhihu article URL")
    parser.add_argument("--output-dir", default=str(DEFAULT_ARTICLES_DIR), help="Output directory")
    parser.add_argument("--cookies-file", default=str(DEFAULT_COOKIES_FILE), help="Path to cookies")
    parser.add_argument("--headless", default="true", help="Run browser headless (true/false)")

    args = parser.parse_args()

    url = args.url
    output_dir = Path(args.output_dir)
    cookies_file = Path(args.cookies_file)
    headless = args.headless.lower() != "false"

    # Validate URL
    if "zhuanlan.zhihu.com/p/" not in url:
        output = build_failure_output("INVALID_URL", "URL must be a Zhihu article URL")
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    # Load cookies
    cookies = []
    if cookies_file.exists():
        try:
            with open(cookies_file, "r", encoding="utf-8") as f:
                cookies = json.load(f)
            eprint(f"[info] Loaded {len(cookies)} cookies")
        except Exception as exc:
            eprint(f"[warn] Failed to load cookies: {exc}")

    if not cookies:
        output = build_failure_output("NO_COOKIES", "No cookies found. Please run zhihu-auth first.")
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    # Fetch article HTML
    html_content, error_code, error_message = fetch_article_with_playwright(
        url, cookies, headless
    )

    if error_message:
        output = build_failure_output(error_code or "FETCH_ERROR", error_message)
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    if not html_content:
        output = build_failure_output("FETCH_ERROR", "Failed to fetch article HTML")
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    # Parse HTML
    eprint("[info] Parsing article...")
    article_data = parse_article_html(html_content, url)

    title = article_data["title"]
    author = article_data["author"]
    published_at = article_data["published_at"]
    content_html = article_data["content_html"]
    content_text = article_data["content_text"]

    if not content_html:
        output = build_failure_output("PARSE_ERROR", "Could not extract article content from page")
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    eprint(f"[info] Title: {title}")
    eprint(f"[info] Author: {author}")

    # Create output directory
    output_dir.mkdir(parents=True, exist_ok=True)
    author_dir = output_dir / sanitize_filename(author)
    author_dir.mkdir(parents=True, exist_ok=True)

    # Convert to markdown
    eprint("[info] Converting to Markdown...")
    md_content, img_paths = html_to_markdown(
        content_html, title, author, published_at, url, author_dir
    )

    # Generate filename
    filename = sanitize_filename(title) + ".md"
    filepath = author_dir / filename

    # Handle duplicates
    counter = 1
    while filepath.exists():
        filename = f"{sanitize_filename(title)}_{counter}.md"
        filepath = author_dir / filename
        counter += 1

    # Save
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(md_content)
        eprint(f"[ok] Saved: {filepath}")
    except Exception as exc:
        output = build_failure_output("WRITE_ERROR", f"Failed to write file: {exc}")
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    word_count = len(content_text.split())

    output = build_success_output(
        file_path=str(filepath),
        title=title,
        author=author,
        word_count=word_count,
        image_count=len(img_paths),
    )
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        error_output = build_failure_output("UNHANDLED_EXCEPTION", str(exc))
        print(json.dumps(error_output, ensure_ascii=False))
        sys.exit(0)
