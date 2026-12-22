"""Helpers for the window tests; run them through tests/headless.sh."""
import os
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# CLIDESK_INSTALLED=1 tests the installed package instead of the checkout.
INSTALLED = bool(os.environ.get("CLIDESK_INSTALLED"))
sys.path.insert(0, "/usr/lib/clidesk" if INSTALLED else str(ROOT))
CLI = ["/usr/bin/clidesk"] if INSTALLED else [sys.executable, str(ROOT / "bin" / "clidesk")]

needs_display = unittest.skipUnless(
    os.environ.get("CLIDESK_GUI_TESTS"), "needs tests/headless.sh")


def wait(condition, timeout=10.0) -> bool:
    from gi.repository import GLib
    context = GLib.MainContext.default()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        while context.iteration(False):
            pass
        if condition():
            return True
        time.sleep(0.01)
    return False


def settle(seconds=0.3) -> None:
    wait(lambda: False, seconds)
