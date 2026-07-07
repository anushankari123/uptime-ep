import os
import time
import uuid
import json
from collections import deque
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)

EMAIL = os.environ.get("USER_EMAIL", "your-login-email@example.com")
START_TIME = time.monotonic()

# --- Metrics ---------------------------------------------------------------

_request_count = 0
_metrics_lock = Lock()

# --- Logs (in-memory ring buffer) -------------------------------------------

_log_buffer = deque(maxlen=1000)
_log_lock = Lock()


def add_log_entry(level: str, path: str, request_id: str, extra: dict | None = None):
    entry = {
        "level": level,
        "ts": time.time(),
        "path": path,
        "request_id": request_id,
    }
    if extra:
        entry.update(extra)
    with _log_lock:
        _log_buffer.append(entry)
    # Also emit structured JSON to stdout (real logging)
    print(json.dumps(entry))


# --- Middleware: count every request + log it -------------------------------

class InstrumentationMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        global _request_count

        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id

        with _metrics_lock:
            _request_count += 1

        add_log_entry("info", request.url.path, request_id)

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


app.add_middleware(InstrumentationMiddleware)


# --- Routes ------------------------------------------------------------------

@app.get("/work")
async def work(n: int = 1):
    n = max(0, n)
    total = 0
    for i in range(n):
        total += i  # trivial CPU work unit
    return {"email": EMAIL, "done": n}


@app.get("/metrics")
async def metrics():
    with _metrics_lock:
        count = _request_count
    body = (
        "# HELP http_requests_total Total number of HTTP requests\n"
        "# TYPE http_requests_total counter\n"
        f"http_requests_total {count}\n"
    )
    return PlainTextResponse(content=body, media_type="text/plain; version=0.0.4")


@app.get("/healthz")
async def healthz():
    uptime = time.monotonic() - START_TIME
    return {"status": "ok", "uptime_s": max(0.0, uptime)}


@app.get("/logs/tail")
async def logs_tail(limit: int = 10):
    limit = max(0, limit)
    with _log_lock:
        entries = list(_log_buffer)[-limit:] if limit > 0 else []
    return JSONResponse(content=entries)


@app.get("/")
async def root():
    return {"status": "ok"}