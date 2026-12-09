"""ASGI application for the verified Monsoon workflow."""

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from contextlib import asynccontextmanager
from datetime import date, timedelta
from threading import Lock
from time import monotonic, perf_counter
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Body, FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import Response

from monsoon.agents.schedule import scheduler
from monsoon.agents.state import AuditRecord, Intent, Outcome, RunResult, WeatherRequest
from monsoon.agents.weather import WeatherUnavailable
from monsoon.api.errors import APIProblem
from monsoon.api.schemas import (
    AdvisoryInput,
    Alerts,
    ChatInput,
    ErrorDetail,
    ErrorInfo,
    ErrorResponse,
    Evaluation,
    Health,
    Regions,
    RegistryView,
)
from monsoon.api.service import ServiceFactory, WeatherService, build_service
from monsoon.api.settings import APISettings

LOG = logging.getLogger("monsoon.api")
PREFIX = "/api/v1"
IssueDate = Annotated[date | None, Query(description="Completed local day, YYYY-MM-DD")]
Region = Annotated[str, Path(min_length=1, max_length=120, examples=["kerala/wayanad"])]


class RateLimit:
    def __init__(self, maximum: int, seconds: int) -> None:
        self.maximum = maximum
        self.seconds = seconds
        self.window = -1
        self.counts: dict[str, int] = {}
        self.lock = Lock()

    def retry_after(self, client: str) -> int:
        now = int(monotonic())
        window = now // self.seconds
        with self.lock:
            if self.window != window:
                self.window = window
                self.counts.clear()
            used = self.counts.get(client, 0)
            if used >= self.maximum:
                return self.seconds - (now % self.seconds)
            self.counts[client] = used + 1
            return 0


def _error(
    request: Request,
    error: APIProblem,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    info = ErrorResponse(
        error=ErrorInfo(
            code=error.code,
            message=error.message,
            request_id=request.state.request_id,
            details=error.details,
        )
    )
    return JSONResponse(info.model_dump(mode="json"), status_code=error.status, headers=headers)


def _service(request: Request) -> WeatherService:
    service: WeatherService | None = request.app.state.service
    if service is None:
        raise APIProblem(503, "service_unavailable", "Weather artifacts are unavailable.")
    return service


def _chat_text(result: RunResult, question: str = "") -> str:
    if result.outcome == Outcome.FALLBACK:
        for check in result.assessment.checks:
            if check.name in {"request_unresolved", "weather_unavailable", "phase_unavailable"}:
                return check.reason
        return "Forecast confidence is low. Check the latest official IMD bulletin."
    parts = []
    if result.data_freshness.status == "stale":
        parts.append(f"Last verified snapshot from {result.source_issue_date}.")
    elif result.data_freshness.status == "provisional":
        parts.append("The weather inputs are provisional.")
    elif result.historical:
        parts.append("Historical replay.")
    if result.advisory is not None:
        # The final event sends each recommendation with its citation references.
        parts.append(result.advisory.headline.rstrip(".") + ".")
    if result.forecasts:
        question = question.casefold()
        rows = result.forecasts
        issue = result.requested_issue_date or rows[0].issue_date
        day_offset = 2 if "tomorrow" in question and not result.historical else 1
        target = issue + timedelta(days=day_offset)
        days = [row for row in rows if row.valid_date == target]
        if not days:
            parts.append(f"The saved forecast does not cover {target}.")
            return " ".join(parts)
        districts = {item.district_id for item in days}
        day = max(days, key=lambda row: row.heavy_probability)
        place = day.district_id.split("/")[-1].replace("-", " ").title()
        if len(districts) == 1:
            parts.append(
                f"In {place} on {day.valid_date}, the median rainfall forecast is "
                f"{day.median_mm:.1f} mm "
                f"and the heavy-rain probability is {100 * day.heavy_probability:.1f}%."
            )
        else:
            parts.append(
                f"On {day.valid_date}, {place} has the highest district heavy-rain probability "
                f"in the requested state ({100 * day.heavy_probability:.1f}%)."
            )
        if "week" in question or "seven" in question or "7 day" in question:
            peak = max(rows, key=lambda row: row.heavy_probability)
            place = peak.district_id.split("/")[-1].replace("-", " ").title()
            parts.append(
                f"Across the forecast week, the highest daily heavy-rain probability is "
                f"{100 * peak.heavy_probability:.1f}% in {place} on {peak.valid_date}."
            )
    elif result.phase is not None:
        phase = result.phase
        parts.append(f"Monsoon phase on {phase.date}: {phase.phase.value.replace('_', ' ')}.")
    elif result.observations:
        parts.append("The IMD rainfall grid needed to assess the monsoon phase is unavailable.")
    if result.observations and (not result.forecasts or "temperature" in question.casefold()):
        if len(result.observations) == 1:
            obs = result.observations[0]
            place = obs.district_id.split("/")[-1].replace("-", " ").title()
            parts.append(f"Estimated rainfall in {place} on {obs.date} was {obs.rainfall_mm:g} mm.")
            if obs.low_c is not None and obs.high_c is not None:
                parts.append(
                    f"Estimated temperatures ranged from {obs.low_c:g} to {obs.high_c:g} °C."
                )
        else:
            parts.append(
                f"Open-Meteo district estimates are available for {result.source_issue_date}."
            )
    return " ".join(parts) or "No weather evidence is available."


def _events(result: RunResult, question: str = "") -> Iterator[str]:
    narrative = _chat_text(result, question)
    for start in range(0, len(narrative), 40):
        data = json.dumps({"text": narrative[start : start + 40]}, ensure_ascii=False)
        yield f"event: token\ndata: {data}\n\n"
    yield f"event: result\ndata: {result.model_dump_json()}\n\n"


def create_app(
    settings: APISettings | None = None,
    factory: ServiceFactory = build_service,
) -> FastAPI:
    config = settings or APISettings()
    rate = RateLimit(config.rate_limit, config.rate_window_seconds)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.service = None
        job = None
        try:
            service = await run_in_threadpool(factory, config)
            application.state.service = service
            if config.schedule:
                job = scheduler(
                    service.runtime, service.pilot_states, service.agent_settings, background=True
                )
                job.start()
        except (OSError, ValueError, RuntimeError, SQLAlchemyError, KeyError, WeatherUnavailable):
            LOG.exception("Weather service started without prepared artifacts")
        try:
            yield
        finally:
            if job is not None and job.running:
                await run_in_threadpool(job.shutdown, wait=True)

    app = FastAPI(
        title="Monsoon weather and advisory API",
        version="1.0",
        description="Verified district forecasts, monsoon phase, alerts, guidance and audits.",
        lifespan=lifespan,
    )
    app.state.service = None

    @app.middleware("http")
    async def trace(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.request_id = uuid4().hex
        start = perf_counter()
        response: Response
        try:
            client = request.client.host if request.client else "local"
            limited = request.url.path.startswith(PREFIX) and request.method != "OPTIONS"
            retry = rate.retry_after(client) if limited else 0
            if retry:
                response = _error(
                    request,
                    APIProblem(429, "rate_limited", "Request limit reached."),
                    headers={"Retry-After": str(retry)},
                )
            else:
                response = await call_next(request)
        except (OSError, SQLAlchemyError):
            LOG.exception("Request could not access local weather artifacts")
            response = _error(
                request, APIProblem(503, "service_unavailable", "Weather storage is unavailable.")
            )
        except Exception:
            LOG.exception("Unhandled weather API error")
            response = _error(request, APIProblem(500, "internal_error", "Request failed."))
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers.setdefault("Cache-Control", "no-store")
        LOG.info(
            json.dumps(
                {
                    "event": "request",
                    "request_id": request.state.request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "elapsed_ms": round((perf_counter() - start) * 1000, 3),
                }
            )
        )
        return response

    @app.exception_handler(APIProblem)
    async def api_error(request: Request, exc: APIProblem) -> JSONResponse:
        return _error(request, exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            ErrorDetail(field=".".join(map(str, item["loc"])), reason=item["msg"])
            for item in exc.errors()
        ]
        return _error(
            request,
            APIProblem(422, "invalid_request", "Request validation failed.", details=details),
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return _error(
            request,
            APIProblem(
                exc.status_code,
                "not_found" if exc.status_code == 404 else "http_error",
                str(exc.detail),
            ),
            headers=exc.headers,
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    router = APIRouter(
        prefix=PREFIX,
        responses={
            404: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            429: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )

    @router.get("/health", summary="Check whether the weather service is ready")
    def health(request: Request) -> Health:
        return Health(model_registry_id=_service(request).registry.run_id)

    @router.get("/regions")
    def regions(request: Request) -> Regions:
        return _service(request).regions

    @router.get("/status/{region:path}", summary="Get the verified monsoon phase and criteria")
    def status(request: Request, region: Region, issue_date: IssueDate = None) -> RunResult:
        return _service(request).weather(region, issue_date, Intent.STATUS)

    @router.get("/forecast/{region:path}", summary="Get the verified seven-lead forecast")
    def forecast(request: Request, region: Region, issue_date: IssueDate = None) -> RunResult:
        return _service(request).weather(region, issue_date, Intent.FORECAST)

    @router.get("/alerts", summary="Rank districts over the three days after issue")
    def alerts(
        request: Request,
        state: Annotated[
            str | None, Query(min_length=1, max_length=120, examples=["Kerala"])
        ] = None,
        issue_date: IssueDate = None,
    ) -> Alerts:
        return _service(request).alerts(state, issue_date)

    @router.post("/advisory")
    def advisory(
        request: Request,
        body: Annotated[
            AdvisoryInput,
            Body(
                openapi_examples={
                    "farmer": {
                        "summary": "Historical farmer advisory",
                        "value": {
                            "region": "kerala/wayanad",
                            "persona": "farmer",
                            "issue_date": "2021-08-01",
                        },
                    },
                }
            ),
        ],
    ) -> RunResult:
        return _service(request).advisory(
            WeatherRequest(
                region=body.region,
                issue_date=body.issue_date,
                intent=Intent.ADVISORY,
                query=body.query,
                persona=body.persona,
            )
        )

    @router.post(
        "/chat",
        response_class=StreamingResponse,
        responses={
            200: {
                "content": {"text/event-stream": {"schema": {"type": "string"}}},
                "description": "Verified token events followed by a complete result event.",
            },
        },
    )
    async def chat(
        request: Request,
        body: Annotated[
            ChatInput,
            Body(
                openapi_examples={
                    "forecast": {
                        "summary": "Forecast question",
                        "value": {"message": "Will it rain in Mysuru on 2021-08-01?"},
                    },
                }
            ),
        ],
    ) -> StreamingResponse:
        service = _service(request)
        result = await run_in_threadpool(
            service.chat,
            WeatherRequest(
                region=body.region,
                issue_date=body.issue_date,
                query=body.message,
                context_region=body.context_region,
                persona=body.persona,
            ),
        )
        return StreamingResponse(
            _events(result, body.message),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
        )

    @router.get("/runs/{run_id}")
    def get_run(
        request: Request,
        run_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")],
    ) -> AuditRecord:
        result = _service(request).runtime.audit_store.get(run_id)
        if result is None:
            raise APIProblem(404, "run_not_found", "Run ID was not found.")
        return result

    @router.get("/models")
    def models(request: Request) -> RegistryView:
        return _service(request).registry

    @router.get("/evaluation")
    def evaluation(request: Request) -> Evaluation:
        return _service(request).evaluation()

    app.include_router(router)
    return app
