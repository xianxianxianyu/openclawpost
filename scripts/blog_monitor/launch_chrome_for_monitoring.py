#!/usr/bin/env python3
"""Launch Chrome with remote debugging enabled for cookie extraction.

Usage:
    python launch_chrome_for_monitoring.py

This script:
  1. Finds your existing Chrome processes
  2. Launches a new Chrome instance with remote debugging on a separate port
     using your existing user profile (so you stay logged in)
  3. The debug port allows other scripts to access the browser

After running this, you can export cookies with:
    python export_zhihu_cookies.py
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2]
CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def find_chrome_user_data_dir() -> str:
    """Find the Chrome user data directory from running Chrome processes."""
    try:
        result = subprocess.run(
            ['wmic', 'process', 'where', "name='chrome.exe'", 'get', 'commandline', '/format:json'],
            capture_output=True, text=True, encoding='utf-8'
        )
        for line in result.stdout.strip().split('\n'):
            if not line:
                continue
            try:
                proc = json.loads(line)
                cmdline = proc.get('CommandLine', '')
                if '--user-data-dir=' in cmdline:
                    # Extract the user data dir from the command line
                    for part in cmdline.split():
                        if part.startswith('--user-data-dir='):
                            return part.split('=', 1)[1].strip('"')
            except json.JSONDecodeError:
                continue
    except Exception as exc:
        print(f"[warn] Could not find Chrome user data dir via wmic: {exc}", file=sys.stderr)

    # Fallback to default location
    return os.path.expanduser("~/AppData/Local/Google/Chrome/User Data")


def is_port_in_use(port: int) -> bool:
    """Check if a port is already in use."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(('localhost', port)) == 0


def wait_for_cdp(port: int, timeout: int = 20) -> bool:
    """Wait for Chrome CDP to be ready."""
    for i in range(timeout):
        time.sleep(1)
        try:
            resp = urllib.request.urlopen(f"http://localhost:{port}/json/version", timeout=2)
            if resp.status == 200:
                return True
        except Exception:
            continue
    return False


def main() -> None:
    print("=" * 60, file=sys.stderr)
    print("Chrome Launcher for Monitoring", file=sys.stderr)
    print("=" * 60, file=sys.stderr)

    # Find the Chrome user data directory
    user_data_dir = find_chrome_user_data_dir()
    print(f"[info] Chrome user data dir: {user_data_dir}", file=sys.stderr)

    if not os.path.isdir(user_data_dir):
        print(f"[error] Chrome user data directory not found: {user_data_dir}", file=sys.stderr)
        print("[error] Please make sure Chrome is installed and you've used it at least once", file=sys.stderr)
        sys.exit(1)

    # Find an available port
    cdp_port = 9222
    for port in [9222, 9223, 9224, 9225]:
        if not is_port_in_use(port):
            cdp_port = port
            break

    print(f"[info] Using CDP port: {cdp_port}", file=sys.stderr)

    # Kill any existing Chrome on this port
    if is_port_in_use(cdp_port):
        print(f"[info] Port {cdp_port} is in use, checking if it's already Chrome...", file=sys.stderr)
        try:
            resp = urllib.request.urlopen(f"http://localhost:{cdp_port}/json/version", timeout=2)
            print(f"[info] Chrome already running with remote debugging on port {cdp_port}", file=sys.stderr)
            print(f"[ok] You can now run: python export_zhihu_cookies.py", file=sys.stderr)
            return
        except Exception:
            pass

    # Launch Chrome with remote debugging
    print("[info] Launching Chrome with remote debugging...", file=sys.stderr)
    print("[info] NOTE: A new Chrome window will open. Don't close it while monitoring.", file=sys.stderr)

    # Use a separate profile directory for the debug instance
    debug_profile_dir = WORKSPACE / "data" / "blog_monitor" / "chrome_debug_profile"
    debug_profile_dir.mkdir(parents=True, exist_ok=True)

    proc = subprocess.Popen([
        CHROME_EXE,
        f"--remote-debugging-port={cdp_port}",
        f"--user-data-dir={user_data_dir}",
        "--profile-directory=Default",
        "--no-first-run",
        "--disable-features=TranslateUI",
        "--disable-blink-features=AutomationControlled",
        "--disable-extensions",
        "https://www.zhihu.com",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    print(f"[info] Chrome process started (PID: {proc.pid})", file=sys.stderr)

    # Wait for Chrome to be ready
    if wait_for_cdp(cdp_port):
        print(f"[ok] Chrome ready on port {cdp_port}", file=sys.stderr)
        print(f"[ok] Now run: python export_zhihu_cookies.py", file=sys.stderr)
    else:
        print("[error] Chrome did not start properly", file=sys.stderr)
        proc.terminate()
        sys.exit(1)


if __name__ == "__main__":
    main()
