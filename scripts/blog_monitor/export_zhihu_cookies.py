#!/usr/bin/env python3
"""Export Zhihu cookies from Chrome's local database.

Usage:
    python export_zhihu_cookies.py

Requirements:
    - Chrome must be CLOSED (database is locked while Chrome is running)
    - You must have logged into zhihu.com in Chrome at least once

This script reads cookies directly from Chrome's SQLite database.
"""

import json
import os
import sqlite3
import sys
import base64
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2]
OUTPUT = WORKSPACE / "data" / "blog_monitor" / "cookies.json"


def get_chrome_key():
    """Get Chrome encryption key on Windows."""
    try:
        import win32crypt
        local_state = os.path.expanduser("~/AppData/Local/Google/Chrome/User Data/Local State")
        with open(local_state, "r", encoding="utf-8") as f:
            state = json.load(f)
        encrypted_key = base64.b64decode(state["os_crypt"]["encrypted_key"])
        encrypted_key = encrypted_key[5:]  # Remove DPAPI prefix
        return win32crypt.CryptUnprotectData(encrypted_key, None, None, None, 0)[1]
    except Exception as exc:
        print(f"[warn] Could not get Chrome key: {exc}", file=sys.stderr)
        return None


def decrypt_value(encrypted: bytes, key):
    """Decrypt a Chrome cookie value."""
    if not encrypted:
        return ""

    # v10/v20 encryption (AES-GCM)
    if encrypted[:3] in (b"v10", b"v20"):
        if not key:
            return ""
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            aesgcm = AESGCM(key)
            return aesgcm.decrypt(encrypted[3:15], encrypted[15:], None).decode("utf-8")
        except Exception:
            return ""

    # DPAPI encryption (older Chrome)
    try:
        import win32crypt
        return win32crypt.CryptUnprotectData(encrypted, None, None, None, 0)[1].decode("utf-8")
    except Exception:
        return ""


def main():
    print("=" * 60, file=sys.stderr)
    print("Zhihu Cookie Exporter", file=sys.stderr)
    print("=" * 60, file=sys.stderr)

    # Get encryption key
    key = get_chrome_key()

    # Find Chrome cookie database
    db_paths = [
        os.path.expanduser("~/AppData/Local/Google/Chrome/User Data/Default/Network/Cookies"),
        os.path.expanduser("~/AppData/Local/Google/Chrome/User Data/Default/Cookies"),
    ]

    cookies = []
    for db_path in db_paths:
        if not os.path.exists(db_path):
            continue

        print(f"[info] Reading: {db_path}", file=sys.stderr)

        try:
            # Use immutable=1 to read even if database is locked
            conn = sqlite3.connect(f"file:{db_path}?immutable=1", uri=True)
            cursor = conn.cursor()
            cursor.execute("""
                SELECT host_key, name, encrypted_value, path, expires_utc, is_secure, is_httponly
                FROM cookies WHERE host_key LIKE '%zhihu%'
            """)
            rows = cursor.fetchall()
            conn.close()

            for host_key, name, encrypted_value, path, expires_utc, is_secure, is_httponly in rows:
                value = decrypt_value(encrypted_value, key)
                if value:
                    cookies.append({
                        "name": name,
                        "value": value,
                        "domain": host_key,
                        "path": path,
                        "expires": expires_utc,
                        "secure": bool(is_secure),
                        "httpOnly": bool(is_httponly),
                    })

            if cookies:
                break  # Got cookies from this path

        except Exception as exc:
            print(f"[error] Failed to read {db_path}: {exc}", file=sys.stderr)
            continue

    if not cookies:
        print("[error] No zhihu cookies found.", file=sys.stderr)
        print("[error] Make sure Chrome is CLOSED and you've logged into zhihu.com", file=sys.stderr)
        sys.exit(1)

    # Check for auth cookies
    has_auth = any(c.get("name") in ("z_c0", "d_c0", "q_c1") for c in cookies)
    if has_auth:
        print("[ok] Found authentication cookies (z_c0/d_c0)", file=sys.stderr)

    # Save to file
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(cookies, f, ensure_ascii=False, indent=2)

    print(f"[ok] Saved {len(cookies)} cookies to {OUTPUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
