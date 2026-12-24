"""Windowless launcher for Magic Trackpad Gestures."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import server

if __name__ == "__main__":
    bg = "--background" in sys.argv
    server.main(open_browser=not bg)
