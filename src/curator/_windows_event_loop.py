from __future__ import annotations

import asyncio
import sys
from typing import Final

WINDOWS_PLATFORM: Final = "win32"


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    if sys.platform == WINDOWS_PLATFORM:
        return asyncio.SelectorEventLoop()
    return asyncio.new_event_loop()
