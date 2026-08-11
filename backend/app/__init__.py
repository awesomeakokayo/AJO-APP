"""Ajo backend application package.

On Windows the default ProactorEventLoop breaks redis-py's asyncio transport
(TCP connects time out), so we force the selector-based loop policy for the
whole process. On POSIX this is a no-op.
"""

import asyncio
import sys

if sys.platform == "win32" and hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
