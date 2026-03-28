---
name: zhihu_article_fetcher
description: Fetch a Zhihu article's full content and save as Markdown with images.
---

# Zhihu Article Fetcher

## Purpose

Use this skill to fetch a Zhihu article's full content (title, author, body) and save it as a Markdown file with images downloaded locally.

This skill is typically used **after** `zhihu-post-monitor` detects new articles.

## When to Use

Trigger this skill when:

- The user wants to save a Zhihu article for offline reading
- `zhihu-post-monitor` detects new articles and the user wants to archive them
- The user provides an article URL and wants it converted to Markdown

## Config Location

| File | Path | Purpose |
|------|------|---------|
| cookies.json | `data/blog_monitor/cookies.json` | Zhihu authentication cookies |
| articles/ | `articles/` | Output directory for downloaded articles |

All paths are relative to the workspace root.

## Execution

Run the fetcher script:

```bash
python scripts/blog_monitor/fetch_zhihu_article.py --url <ARTICLE_URL>
```

### Required Arguments

| Argument | Description |
|----------|-------------|
| `--url` | Full Zhihu article URL (e.g., `https://zhuanlan.zhihu.com/p/xxxxx`) |

### Optional Arguments

| Argument | Default | Description |
|----------|---------|-------------|
| `--output-dir` | `articles/` | Directory to save articles |
| `--cookies-file` | `data/blog_monitor/cookies.json` | Path to cookies |
| `--headless` | `true` | Run browser headless (`true`/`false`) |

## Expected Output

The script prints **valid JSON** to stdout.

### Success shape

```json
{
  "ok": true,
  "file": "articles/作者名/article_title.md",
  "title": "Article Title",
  "author": "Author Name",
  "word_count": 1234,
  "image_count": 5,
  "checked_at": "2026-03-28T20:10:00+08:00"
}
```

### Failure shape

```json
{
  "ok": false,
  "error": {
    "code": "AUTH_ERROR",
    "message": "HTTP 403 - cookies may be expired"
  },
  "checked_at": "2026-03-28T20:10:00+08:00"
}
```

## Article Format

Downloaded articles are saved as Markdown with:

```markdown
---
title: "Article Title"
author: "Author Name"
published: "2026-03-28"
source: "https://zhuanlan.zhihu.com/p/xxxxx"
---

# Article Title

[Article body content...]

---
> 本文由 [知乎用户 作者名](https://www.zhihu.com) 创作。
> 首发于 [知乎](https://zhuanlan.zhihu.com/p/xxxxx)。
> 采用 [知乎协议](https://www.zhihu.com/terms/zhihu-agreement) 进行许可。
```

Images are downloaded to the same author subdirectory and referenced by relative path.

## Report Rules

### If `ok=true`

Report:
- Article title and author
- File save path
- Word count and image count

### If `ok=false`

Report:
- Error code and message
- Suggestion to re-run `zhihu-auth` if cookies are expired

## Workflow Example

```
1. Run zhihu-post-monitor to detect new articles
2. For each new article URL:
   python scripts/blog_monitor/fetch_zhihu_article.py --url <URL>
3. Articles are saved to articles/<author>/<title>.md
```

## Safety Rules

1. Only fetch articles from `zhuanlan.zhihu.com/p/` URLs
2. Always include attribution to the original author and source
3. Do not modify the article content (preserve original text)
4. Downloaded images are for personal use only
5. Respect copyright - this is for personal archiving, not redistribution

## Error Codes

| Code | Meaning |
|------|---------|
| `INVALID_URL` | URL is not a valid Zhihu article URL |
| `NO_COOKIES` | No cookies found - run `zhihu-auth` first |
| `AUTH_ERROR` | HTTP 403 - cookies expired or invalid |
| `HTTP_ERROR` | Page returned non-200 status |
| `PAGE_ERROR` | Failed to load the article page |
| `PARSE_ERROR` | Could not extract article content |
| `FETCH_ERROR` | General fetching error |
| `WRITE_ERROR` | Failed to write the output file |
