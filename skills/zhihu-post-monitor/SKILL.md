---
name: zhihu_post_monitor
description: Check monitored Zhihu user post pages for new posts.
---

# Zhihu Post Monitor

## Purpose

Use this skill to check configured Zhihu user posts pages and report whether there are new posts.

Do **not** improvise arbitrary scraping strategies. Always call the local checker script using the stable command contract below.

## When to Use

Trigger this skill when the user asks to:

- check whether a monitored Zhihu user has new posts
- run the routine Zhihu post monitoring flow
- inspect one configured source by `source_id`

## Config Location

| File | Path | Purpose |
|------|------|---------|
| sources.json | `data/blog_monitor/sources.json` | List of monitored Zhihu sources |
| state.json | `data/blog_monitor/state.json` | Previously seen posts for dedupe |
| artifacts | `artifacts/blog_monitor/` | Debug output on failure |

All paths are relative to the workspace root.

## Execution

Run the checker script:

```bash
python scripts/blog_monitor/check_zhihu_posts.py --source-id <SOURCE_ID>
```

Optional flags:

| Flag | Default | Description |
|------|---------|-------------|
| `--sources-file` | `data/blog_monitor/sources.json` | Path to sources config |
| `--state-file` | `data/blog_monitor/state.json` | Path to state file |
| `--artifacts-dir` | `artifacts/blog_monitor` | Path to artifacts directory |
| `--headless` | `true` | Run browser headless (`true`/`false`) |

## Expected Output

The script prints **valid JSON** to stdout. All logs go to stderr.

### Success shape

```json
{
  "source_id": "zhihu_mu_zi_jing_posts",
  "ok": true,
  "checked_at": "2026-03-28T17:30:00+08:00",
  "current_count": 8,
  "new_count": 2,
  "new_items": [
    {
      "title": "New Post A",
      "url": "https://zhuanlan.zhihu.com/p/111111111",
      "published_at": "2026-03-27T10:00:00+08:00",
      "source_url": "https://www.zhihu.com/people/mu-zi-jing-50-13/posts"
    }
  ]
}
```

### Failure shape

```json
{
  "source_id": "zhihu_mu_zi_jing_posts",
  "ok": false,
  "checked_at": "2026-03-28T17:30:00+08:00",
  "error": {
    "code": "SELECTOR_MISMATCH",
    "message": "Could not find any post cards on page"
  },
  "debug_dir": "artifacts/blog_monitor/zhihu_mu_zi_jing_posts/2026-03-28T17-30-00"
}
```

## Report Rules

### If `ok=true` and `new_count=0`

Report:
- Source name
- Checked time
- "No new posts found"
- Current visible post count

### If `ok=true` and `new_count>0`

Report:
- Source name
- Checked time
- Number of new posts found
- List each new post with title and URL
- Published time if available

### If `ok=false`

Report:
- Source name
- "Check failed"
- Error code
- Error message
- Debug artifact path (if available)

## Debug Rules

On failure, the script saves debug artifacts to:

```
artifacts/blog_monitor/<source_id>/<timestamp>/
```

Contents:
- `page.html` — raw page HTML
- `screenshot.png` — page screenshot
- `meta.json` — source id, url, checked time, error details
- `error.json` — error code and message

If a check fails, inspect `debug_dir` for diagnosis. Do not delete artifacts automatically.

## Safety Rules

1. Only call the local checker script. Never run arbitrary scraping code.
2. Never modify `sources.json` or `state.json` manually unless the user asks.
3. Never overwrite `state.json` with empty data if a fetch failed.
4. Only report new posts when `ok=true`.
5. Do not follow redirects to external sites.
6. Keep all data local. Do not send data to remote services.

## Error Codes

| Code | Meaning |
|------|---------|
| `CONFIG_ERROR` | sources.json could not be loaded |
| `SOURCE_NOT_FOUND` | No source matches the given source-id |
| `HTTP_ERROR` | Page returned HTTP 4xx/5xx |
| `SELECTOR_MISMATCH` | Page loaded but no post cards found |
| `PLAYWRIGHT_ERROR` | Browser/playwright failure |
| `UNHANDLED_EXCEPTION` | Unexpected script crash |
