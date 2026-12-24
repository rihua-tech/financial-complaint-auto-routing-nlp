"""Single-origin, synthetic-only portfolio demo."""

import builtins
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys
from time import perf_counter
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Receive, Scope, Send

from app.examples import EXAMPLES
from src.inference import ComplaintRouter

STATIC = Path(__file__).parent / "static"
MAX_BODY = 512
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


def log_prediction(event: dict) -> None:
    # Keep the newline in the same write so concurrent requests cannot split events.
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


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
                MutableHeaders(scope=message).update(SECURITY_HEADERS)
            await send(message)

        try:
            if scope["query_string"]:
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
        except Exception:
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
        # Custom exception names can contain arbitrary data. Log only built-in types.
        kind = type(exc)
        log_prediction({
            "severity": "ERROR",
            "event": "prediction_error",
            "status": 500,
            "exception_type": kind.__name__ if getattr(builtins, kind.__name__, None) is kind else "Exception",
            "model_version": router.model_version,
        })
        return error(500, "Prediction unavailable. Please retry.")
    log_prediction({
        "event": "prediction",
        "status": 200,
        "latency_ms": round((perf_counter() - start) * 1000, 2),
        "outcome": result.routing_decision,
        "model_version": router.model_version,
    })
    return result
