"""Keeps track of the live recording connection for each (session, role).

One role of one visit has at most one live connection. When the browser
reconnects after a network drop, or Stop's final transcription arrives, the old
connection is stopped first and its last transcript save finishes before
anything new is read or written. Without this, the old connection's final save
could land after the new one's and wipe what was said since the drop.

The app runs as a single backend process, so an in-memory map is enough.
"""

import asyncio
import logging

logger = logging.getLogger(__name__)

STOP_WAIT_SECONDS = 20.0


def normalize_role(raw: str | None) -> tuple[str, str]:
    """Map the role names the browser sends to (role, file suffix)."""
    value = (raw or "senior_doctor").lower()
    if "nurse" in value:
        return "nurse", "nurse"
    if "junior" in value or "jr" in value:
        return "junior_doctor", "junior"
    return "senior_doctor", "senior"


class LiveStream:
    def __init__(self):
        # Set once this connection's final transcript save is done (or failed).
        self.lines_saved = asyncio.Event()
        self.send_task: asyncio.Task | None = None

    def stop(self):
        if self.send_task and not self.send_task.done():
            self.send_task.cancel()


_live: dict[tuple[str, str], LiveStream] = {}


async def stop_and_wait(session_id, role: str, timeout: float = STOP_WAIT_SECONDS) -> bool:
    """Stop the live connection for this role (if any) and wait for its final save.

    Returns False if it did not finish in time; the caller goes on anyway."""
    live = _live.get((str(session_id), role))
    if live is None or live.lines_saved.is_set():
        return True
    live.stop()
    try:
        await asyncio.wait_for(live.lines_saved.wait(), timeout)
        return True
    except asyncio.TimeoutError:
        logger.warning("Earlier %s connection for %s did not finish saving within %ss",
                       role, session_id, timeout)
        return False


def register(session_id, role: str) -> LiveStream:
    live = LiveStream()
    _live[(str(session_id), role)] = live
    return live


def release(session_id, role: str, live: LiveStream):
    live.lines_saved.set()
    key = (str(session_id), role)
    if _live.get(key) is live:
        del _live[key]
