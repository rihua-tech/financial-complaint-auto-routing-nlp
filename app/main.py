"""Single-origin, synthetic-only portfolio demo."""

import builtins
from collections import deque
from contextlib import asynccontextmanager
import json
from math import ceil
from pathlib import Path
import sys
from threading import Lock
from time import monotonic, perf_counter
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Receive, Scope, Send

from app.examples import EXAMPLES
from src.inference import ComplaintRouter, MODEL_VERSION

STATIC = Path(__file__).parent / "static"
MAX_BODY = 512
REVALIDATE = "private, no-cache"
CACHEABLE = {"/static/" + name for name in ("app.js", "styles.css", "InterVariable.woff2", "OFL.txt")}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; "
                               "frame-ancestors 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-store",
}


def error(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status)


def rate_limited(wait: int, *, homepage: bool) -> Response:
    headers = {"Retry-After": str(wait)}
    if not homepage:
        return JSONResponse({"detail": "Too many requests. Please try again shortly."},
                            status_code=429, headers=headers)
    unit = "second" if wait == 1 else "seconds"
    return HTMLResponse(f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <title>Demo busy | Financial Complaint Router</title>
</head>
<body>
  <main>
    <h1>Financial Complaint Router</h1>
    <p>The demo is busy. Please wait {wait} {unit} before trying again.</p>
    <a href="/">Try the demo again</a>
  </main>
</body>
</html>""", status_code=429, headers=headers)


def log_event(event: dict) -> None:
    # Keep the newline in the same write so concurrent requests cannot split events.
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def log_failure(event: str, exc: Exception) -> None:
    # Even a custom exception's class name can contain private data.
    kind = type(exc)
    log_event({
        "severity": "ERROR", "event": event, "status": 500,
        "exception_type": kind.__name__ if getattr(builtins, kind.__name__, None) is kind else "Exception",
        "model_version": MODEL_VERSION,
    })


class RequestLimits:
    """Process-local rolling minutes. Store admission times only, never client identifiers."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.lock = Lock()
        self.requests = deque(maxlen=600)
        self.posts = deque(maxlen=60)

    def retry_after(self, method: str) -> int:
        windows = (self.requests, self.posts) if method == "POST" else (self.requests,)
        with self.lock:
            now = self.clock()
            wait = 0
            for window in windows:
                while window and window[0] <= now - 60:
                    window.popleft()
                if len(window) == window.maxlen:
                    wait = max(wait, ceil(window[0] + 60 - now), 1)
            if not wait:
                for window in windows:
                    window.append(now)
            return wait


def unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate fields")
    return dict(pairs)


class DemoGuard:
    """Limit even chunked requests before JSON decoding and sanitize failures."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def secure_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                headers.update(SECURITY_HEADERS)
                if scope["path"] in CACHEABLE and message["status"] in (200, 206, 304):
                    headers["Cache-Control"] = REVALIDATE
            await send(message)

        try:
            method, path = scope["method"], scope["path"]
            homepage = method == "GET" and path == "/"
            if not (method == "GET" and path == "/health" and not scope["query_string"]):
                wait = scope["app"].state.limits.retry_after(method)
                if wait:
                    response = rate_limited(wait, homepage=homepage)
                    return await response(scope, receive, secure_send)
            if scope["query_string"] and not homepage:
                return await error(400, "Query parameters are disabled.")(scope, receive, secure_send)
            if scope["method"] == "POST":
                headers = Headers(scope=scope)
                if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                    return await error(415, "JSON required.")(scope, receive, secure_send)
                length = headers.get("content-length", "0")
                if not length.isascii() or not length.isdigit() or len(length) > 10:
                    return await error(400, "Invalid length.")(scope, receive, secure_send)
                too_large = error(413, "Request too large.")
                if int(length) > MAX_BODY:
                    return await too_large(scope, receive, secure_send)
                body = bytearray()
                async for chunk in Request(scope, receive).stream():
                    if len(body) + len(chunk) > MAX_BODY:
                        return await too_large(scope, receive, secure_send)
                    body.extend(chunk)
                try:
                    json.loads(body.decode("utf-8"), object_pairs_hook=unique_fields)
                except ValueError:
                    return await error(400, "Invalid JSON.")(scope, receive, secure_send)

                async def replay():
                    return {"type": "http.request", "body": bytes(body), "more_body": False}

                receive = replay
            await self.app(scope, receive, secure_send)
        except ClientDisconnect:
            # The peer is gone. Neither send a response nor report an application error.
            return
        except Exception as exc:
            log_failure("request_error", exc)
            if not started:
                await error(500, "Service unavailable. Please retry.")(scope, receive, secure_send)


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    example_id: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_]+$")


class Example(BaseModel):
    example_id: str
    title: str
    text: str


class RouteResponse(BaseModel):
    """Only the display contract is public. Scores are uncalibrated signals."""

    model_config = ConfigDict(from_attributes=True, strict=True)
    predicted_category: str | None
    routing_decision: Literal["auto_route", "human_review"]
    review_reason: str | None
    top_score: FiniteFloat | None
    score_margin: FiniteFloat | None
    min_top_score: FiniteFloat
    min_score_margin: FiniteFloat
    top_passed: bool
    margin_passed: bool
    model_version: str
    score_interpretation: str
    notice: str = "Recommendation only. No operational review queue is connected."


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.limits = RequestLimits()
    app.state.router = ComplaintRouter()
    yield


app = FastAPI(title="Financial Complaint Router", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(DemoGuard)


# Resolve relative asset and API URLs from the root before StaticFiles handles the path.
@app.get("/static/index.html", include_in_schema=False)
def redirect_static_index():
    return RedirectResponse("/", status_code=307)


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return error(422, "Provide only a valid example_id.")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


@app.get("/health")
def health(request: Request) -> dict[str, str]:
    return {"status": "ok", "model_version": request.app.state.router.model_version}


@app.get("/v1/examples")
def examples() -> list[Example]:
    return [Example(example_id=key, title=title, text=text) for key, (title, text) in EXAMPLES.items()]


@app.post("/v1/route", response_model=RouteResponse)
def route(payload: RouteRequest, request: Request):
    """Run fresh inference for one of the synthetic IDs returned by GET /v1/examples."""
    if payload.example_id not in EXAMPLES:
        return error(422, "Unknown example.")
    router = request.app.state.router
    start = perf_counter()
    try:
        result = RouteResponse.model_validate(router.route(EXAMPLES[payload.example_id][1]))
    except Exception as exc:
        log_failure("prediction_error", exc)
        return error(500, "Prediction unavailable. Please retry.")
    log_event({
        "event": "prediction",
        "status": 200,
        "latency_ms": round((perf_counter() - start) * 1000, 2),
        "outcome": result.routing_decision,
        "model_version": router.model_version,
    })
    return result
