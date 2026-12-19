"""Frozen application entry point for macOS and Linux."""
import os

from whiteline.desktop_window import run

if __name__ == "__main__":
    raise SystemExit(run(smoke_test=os.environ.get("WHITELINE_DESKTOP_SMOKE_TEST") == "1"))
