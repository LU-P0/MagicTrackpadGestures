"""Cross-platform input listener factory (Windows Raw Input / macOS MultitouchSupport)."""

from __future__ import annotations

import sys
from typing import Callable


def create_input_listener(on_report: Callable[[dict], None]):
    if sys.platform == "win32":
        from raw_input import RawInputListener
        return RawInputListener(on_report)
    if sys.platform == "darwin":
        from mac_input import MacMultitouchListener
        return MacMultitouchListener(on_report)

    class _UnsupportedListener:
        registered = False
        error = f"Sistema operacional não suportado ainda: {sys.platform} (suporte atual: Windows e macOS)"
        report_count = 0
        last_report_ts = 0.0

        def start(self, timeout: float = 3.0) -> bool:
            return False

        def stop(self) -> None:
            pass

    return _UnsupportedListener()
