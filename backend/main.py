import os
import sys
import asyncio

# Fix Python 3.13 Windows SelectorSocketTransport._write_send buffer bug:
# When uvicorn runs with --reload on Windows, it uses WindowsSelectorEventLoopPolicy.
# In Python 3.13, selector_events._SelectorSocketTransport._write_send has an assert
# `assert self._buffer, 'Data should not be empty'` which fails when a write callback
# fires on an empty buffer (e.g. during WebSocket disconnect / flush).
if sys.platform == "win32":
    try:
        import asyncio.selector_events
        _orig_write_send = asyncio.selector_events._SelectorSocketTransport._write_send

        def _safe_write_send(self):
            if not self._buffer:
                try:
                    self._loop._remove_writer(self._sock_fd)
                except Exception:
                    pass
                return
            return _orig_write_send(self)

        asyncio.selector_events._SelectorSocketTransport._write_send = _safe_write_send
    except Exception:
        pass
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    except Exception:
        pass

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.requests import Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from database import engine
from routers import stream_router

from routers import batch_router
from routers import session_router
from routers import template_router
from routers import note_router
from routers import recording_router
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Care Echo Backend API", version="1.0.0")

_cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|\d+\.\d+\.\d+\.\d+)(:\d+)?",
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(session_router.router)
app.include_router(template_router.router)
app.include_router(stream_router.router)
app.include_router(batch_router.router)
app.include_router(note_router.router)
app.include_router(recording_router.router)

@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error on {request.url.path}: {type(exc).__name__}: {exc}", exc_info=True)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})

@app.get("/health")
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}


if __name__ == "__main__":
    import uvicorn
    # Use proactor loop on Windows to avoid SelectorSocketTransport buffer assertions
    uvicorn.run("main:app", host="127.0.0.1", port=8001, reload=True, loop="asyncio")