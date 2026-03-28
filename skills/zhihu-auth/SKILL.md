---
name: zhihu_auth
description: Authenticate with Zhihu by scanning QR code, export cookies for later use.
---

# Zhihu Auth

## Purpose

Use this skill to authenticate with Zhihu and export login cookies to `data/blog_monitor/cookies.json`.

The authentication is required once (cookies persist for a long time). After authentication, the `zhihu-post-monitor` skill can check posts without login issues.

## When to Use

Trigger this skill when:

- The user says "login to Zhihu" or "authenticate Zhihu"
- The `zhihu-post-monitor` skill fails due to authentication issues (e.g., HTTP 403)
- The user wants to refresh the authentication cookies

## Config Location

| File | Path | Purpose |
|------|------|---------|
| cookies.json | `data/blog_monitor/cookies.json` | Exported Zhihu authentication cookies |

All paths are relative to the workspace root.

## Execution

Run the authentication script:

```bash
python scripts/blog_monitor/auth_zhihu.py
```

This will:
1. Open a visible browser window
2. Navigate to Zhihu QR code login page
3. Print instructions to the user
4. Wait for the user to scan the QR code with Zhihu app
5. Detect successful login
6. Export cookies and close browser

## Expected Output

The script prints **valid JSON** to stdout. All logs go to stderr.

### Success shape

```json
{
  "ok": true,
  "cookies_exported": "data/blog_monitor/cookies.json",
  "cookie_count": 17,
  "auth_cookies_found": ["z_c0", "d_c0"]
}
```

### Failure shape

```json
{
  "ok": false,
  "error": {
    "code": "AUTH_TIMEOUT",
    "message": "Login timeout - no QR code scan detected within 120 seconds"
  }
}
```

## Report Rules

### If `ok=true`

Report:
- "Zhihu authentication successful"
- Number of cookies exported
- File path

### If `ok=false`

Report:
- "Zhihu authentication failed"
- Error code
- Error message

## Safety Rules

1. Only use the official Zhihu signin page for authentication
2. Never ask for or handle username/password (QR code only)
3. Cookies are stored locally only - never sent to external services
4. The browser window is visible by default so the user can verify the page
5. Close the browser window only after successful authentication

## Error Codes

| Code | Meaning |
|------|---------|
| `BROWSER_ERROR` | Failed to launch browser |
| `PAGE_ERROR` | Failed to load Zhihu login page |
| `AUTH_TIMEOUT` | User did not scan QR code within timeout |
| `AUTH_FAILED` | QR scan failed or was rejected |
| `EXPORT_ERROR` | Failed to save cookies to file |
