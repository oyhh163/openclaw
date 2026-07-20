#!/usr/bin/env python3
"""Patch chrome_launcher: verify profile on open port matches requested account."""
from __future__ import annotations

from pathlib import Path

P = Path("/root/.openclaw/workspace/skills/xiaohongshuskills/scripts/chrome_launcher.py")
text = P.read_text(encoding="utf-8")

HELPER = '''
def get_port_profile_dir(port: int) -> str | None:
    """Read user-data-dir from the Chrome process bound to this CDP port."""
    import re
    import subprocess

    try:
        ps = subprocess.check_output(["ps", "aux"], text=True, errors="replace")
    except Exception:
        return None

    needle = f"--remote-debugging-port={port}"
    for line in ps.splitlines():
        if needle not in line or "user-data-dir=" not in line:
            continue
        m = re.search(r"--user-data-dir=([^\\s]+)", line)
        if m:
            return m.group(1).rstrip('"').rstrip("'")
    return None


def port_matches_account(port: int, account: str | None) -> bool:
    """True when the Chrome on port uses the expected account profile."""
    if not is_port_open(port):
        return False
    expected = get_user_data_dir(account)
    actual = get_port_profile_dir(port)
    if not actual:
        return True
    return os.path.normpath(actual) == os.path.normpath(expected)

'''

OLD_ENSURE = '''def ensure_chrome(
    port: int = CDP_PORT,
    headless: bool = False,
    account: Optional[str] = None,
) -> bool:
    """
    Ensure Chrome is running with remote debugging on the given port.

    Args:
        port: CDP remote debugging port.
        headless: If True, launch in headless mode when starting a new instance.
            If Chrome is already running, this parameter is ignored.
        account: Account name to use. If None, uses the default account.

    Returns True if Chrome is available, False otherwise.
    """
    if is_port_open(port):
        return True
    try:
        launch_chrome(port, headless=headless, account=account)
        return is_port_open(port)
    except FileNotFoundError as e:
        print(f"[chrome_launcher] Error: {e}", file=sys.stderr)
        return False'''

NEW_ENSURE = '''def ensure_chrome(
    port: int = CDP_PORT,
    headless: bool = False,
    account: Optional[str] = None,
) -> bool:
    """
    Ensure Chrome is running with remote debugging on the given port.

    Args:
        port: CDP remote debugging port.
        headless: If True, launch in headless mode when starting a new instance.
            If Chrome is already running, this parameter is ignored.
        account: Account name to use. If None, uses the default account.

    Returns True if Chrome is available, False otherwise.
    """
    if is_port_open(port) and not port_matches_account(port, account):
        actual = get_port_profile_dir(port)
        expected = get_user_data_dir(account)
        print(
            f"[chrome_launcher] Port {port} uses profile {actual!r}, "
            f"expected {expected!r} for account {account!r}; restarting…"
        )
        restart_chrome(port=port, headless=headless, account=account)
    elif is_port_open(port):
        if account:
            global _current_account
            _current_account = account
        return True
    try:
        launch_chrome(port, headless=headless, account=account)
        return is_port_open(port)
    except FileNotFoundError as e:
        print(f"[chrome_launcher] Error: {e}", file=sys.stderr)
        return False'''

if "def get_port_profile_dir" not in text:
    anchor = "def is_port_open(port: int, host: str = \"127.0.0.1\") -> bool:"
    if anchor not in text:
        raise SystemExit("anchor not found for helper insert")
    text = text.replace(anchor, HELPER + "\n" + anchor, 1)
    print("inserted profile helpers")
else:
    print("profile helpers already present")

if OLD_ENSURE not in text:
  if "port_matches_account" in text and "expected {expected!r}" in text:
    print("ensure_chrome already patched")
  else:
    raise SystemExit("ensure_chrome block not found")
else:
    text = text.replace(OLD_ENSURE, NEW_ENSURE, 1)
    print("patched ensure_chrome")

P.write_text(text, encoding="utf-8")
