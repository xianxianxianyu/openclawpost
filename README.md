# openclawpost

Three OpenClaw skills for monitoring Zhihu user posts and fetching articles.

## What's Included

| Skill | Description |
|-------|-------------|
| `zhihu-auth` | Authenticate with Zhihu via QR code, export cookies |
| `zhihu-post-monitor` | Check monitored Zhihu users for new posts |
| `zhihu-article-fetcher` | Download Zhihu articles as Markdown with images |

## Installation

### 1. Copy files to your OpenClaw workspace

```
cp -r skills/   YOUR_WORKSPACE/skills/
cp -r scripts/  YOUR_WORKSPACE/scripts/
```

### 2. Install Python dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

### 3. Configure your monitored sources

Copy the example config and edit it:

```bash
cp data/blog_monitor/sources.example.json YOUR_WORKSPACE/data/blog_monitor/sources.json
```

Edit `sources.json` — replace `YOUR_URL_TOKEN` with the actual Zhihu user's URL token. You can find it in their profile URL: `https://www.zhihu.com/people/THIS_IS_THE_URL_TOKEN/posts`.

Add more sources by adding objects to the `sources` array:

```json
{
  "sources": [
    {
      "id": "zhihu_user_a_posts",
      "name": "User A",
      "platform": "zhihu",
      "url": "https://www.zhihu.com/people/user-a/posts",
      "enabled": true,
      "check_mode": "list_only",
      "list_strategy": "playwright",
      "dedupe_key": "canonical_url"
    },
    {
      "id": "zhihu_user_b_posts",
      "name": "User B",
      "platform": "zhihu",
      "url": "https://www.zhihu.com/people/user-b/posts",
      "enabled": true,
      "check_mode": "list_only",
      "list_strategy": "playwright",
      "dedupe_key": "canonical_url"
    }
  ]
}
```

### 4. Authenticate

Tell OpenClaw to run the `zhihu-auth` skill, or manually:

```bash
python scripts/blog_monitor/auth_zhihu.py
```

A Chrome window will open — scan the QR code with your Zhihu app. Cookies are saved to `data/blog_monitor/cookies.json`.

### 5. Monitor & Fetch

Use the skills through OpenClaw, or manually:

```bash
# Check for new posts
python scripts/blog_monitor/check_zhihu_posts.py --source-id zhihu_user_a_posts

# Fetch an article
python scripts/blog_monitor/fetch_zhihu_article.py --url https://zhuanlan.zhihu.com/p/123456789
```

## Directory Structure

```
your-workspace/
  skills/
    zhihu-auth/SKILL.md
    zhihu-post-monitor/SKILL.md
    zhihu-article-fetcher/SKILL.md
  scripts/
    blog_monitor/
      auth_zhihu.py
      check_zhihu_posts.py
      fetch_zhihu_article.py
      launch_chrome_for_monitoring.py
      export_zhihu_cookies.py
  data/
    blog_monitor/
      sources.json          # your config (not in repo)
      cookies.json          # auth cookies (not in repo)
      state.json            # dedup state (auto-generated)
  articles/                 # fetched articles (auto-generated)
  artifacts/                # debug output (auto-generated)
```

## Requirements

- Python 3.10+
- Google Chrome installed
- Windows (scripts use Windows Chrome paths; adapt `chrome_exe` variable for other OS)

## Notes

- `export_zhihu_cookies.py` is a Windows-only alternative for cookie extraction (reads from Chrome's SQLite DB). The main auth flow uses `auth_zhihu.py` which works cross-platform via Playwright.
- Cookies expire periodically. Re-run `zhihu-auth` when you get HTTP 403 errors.
- All data stays local. Nothing is sent to external services.
