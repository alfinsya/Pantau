import json
import logging
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from pantau.accounts import router as account_router
from pantau.ai_assistant import router as assistant_router
from pantau.ai_gateway import router as ai_router
from pantau.connectors import router as connectors_router
from pantau.dashboards_v2 import router as dashboard_router
from pantau.data_studio import router as studio_router
from pantau.database import make_engine
from pantau.dataset_lifecycle import router as lifecycle_router
from pantau.datasets_v2 import router as datasets_router
from pantau.errors import ApiError
from pantau.feed import router as feed_router
from pantau.imports import router as import_router
from pantau.mail_delivery import router as recovery_router
from pantau.ml_v2 import router as ml_router
from pantau.monitoring import request_state
from pantau.monitoring import router as monitoring_router
from pantau.news_search import router as news_search_router
from pantau.project_access import router as project_access_router
from pantau.projects import router as project_router
from pantau.reports import router as report_router
from pantau.reviews import router as review_router
from pantau.routes import router
from pantau.scenarios import router as scenario_router
from pantau.search_v2 import router as search_router
from pantau.sentiment_workflow import router as sentiment_workflow_router
from pantau.settings import Settings
from pantau.snapshots import router as snapshot_router
from pantau.social_analytics import router as social_router
from pantau.upload_limit import UploadLimit
from pantau.visualization import router as visualization_router
from pantau.workflows import router as workflow_router

logger = logging.getLogger("pantau.requests")
SCHEMA_HEAD = "0012_scheduled_insights"


def readiness(engine):
    with engine.connect() as conn:
        role = (
            conn.execute(
                text("""
            SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user
        """)
            )
            .mappings()
            .one()
        )
        head = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        protected = conn.execute(
            text("""
            SELECT count(*) FROM pg_class WHERE oid IN ('workspaces'::regclass,'memberships'::regclass,
                'projects'::regclass,'brands'::regclass,'brand_rule_versions'::regclass,
                'source_connections'::regclass,'jobs'::regclass,'import_batches'::regclass,
                'import_payloads'::regclass,'row_issues'::regclass,'mentions'::regclass,
                'mention_versions'::regclass,'import_publications'::regclass,
                'sentiment_assessments'::regclass,'association_sets'::regclass,'brand_mentions'::regclass,
                'dataset_revisions'::regclass,'dataset_revision_items'::regclass,'provenance_operations'::regclass,
                'query_snapshots'::regclass,'snapshot_mentions'::regclass,'snapshot_blocks'::regclass,'snapshot_requests'::regclass,
                to_regclass('reports'),to_regclass('report_revisions'),to_regclass('report_operations'),
                to_regclass('session_revocations'),to_regclass('accounts'),to_regclass('account_sessions'),
                to_regclass('login_limits'),to_regclass('audit_events'),to_regclass('analytical_datasets'),
                to_regclass('analytical_revisions'),to_regclass('analytical_records'),to_regclass('ai_providers'),
                to_regclass('analytical_runs'),to_regclass('analytical_dashboards'),
                to_regclass('project_resources'),to_regclass('operation_jobs'),
                to_regclass('global_connectors'),to_regclass('password_resets'),to_regclass('runtime_heartbeats'),
                to_regclass('notification_outbox'),to_regclass('nlp_results'),
                to_regclass('project_acl'),to_regclass('project_members'))
            AND relrowsecurity AND relforcerowsecurity AND pg_get_userbyid(relowner) <> current_user
        """)
        ).scalar_one()
        expected = {SCHEMA_HEAD: 46}.get(head)
        if role["rolsuper"] or role["rolbypassrls"] or expected is None or protected != expected:
            raise ApiError(503, "DATABASE_NOT_READY", "Konfigurasi isolasi database belum siap.", True)


def error_response(request: Request, status: int, code: str, message: str, retryable: bool = False):
    return JSONResponse(
        status_code=status,
        content={
            "code": code,
            "message": message,
            "retryable": retryable,
            "correlation_id": getattr(request.state, "correlation_id", ""),
        },
    )


def create_app(settings: Settings | None = None, engine=None):
    settings = settings or Settings()
    app = FastAPI(
        title="Pantau Data Analytics API",
        version="2.0.0",
        description=(
            "Authenticated project-scoped analytics, connectors, immutable datasets, ML, AI and reporting."
        ),
        docs_url=None if settings.app_env == "production" else "/docs",
        redoc_url=None if settings.app_env == "production" else "/redoc",
        openapi_url=None if settings.app_env == "production" else "/openapi.json",
    )
    app.state.settings = settings
    app.state.request_metrics = request_state()
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    app.state.engine = engine or make_engine(app.state.settings.database_url.get_secret_value())
    app.add_middleware(UploadLimit, max_bytes=app.state.settings.import_max_bytes)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[app.state.settings.production_host]
        if app.state.settings.app_env == "production"
        else ["127.0.0.1", "localhost", "testserver"],
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[app.state.settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key"],
    )

    @app.middleware("http")
    async def safe_request(request: Request, call_next):
        request.state.correlation_id = str(uuid4())
        start = perf_counter()
        client = request.client.host if request.client else ""
        allowed_clients = {"127.0.0.1", "::1"}
        if app.state.settings.app_env == "test":
            allowed_clients.add("testclient")
        if app.state.settings.app_env != "production" and client not in allowed_clients:
            response = error_response(
                request, 403, "LOCAL_ONLY", "Mode pengembangan hanya untuk akses lokal."
            )
        elif settings.app_env == "production" and request.url.path.startswith("/v1/dev/"):
            response = error_response(request, 404, "NOT_FOUND", "Endpoint tidak tersedia.")
        elif request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("origin") not in (
            {app.state.settings.frontend_origin}
            if app.state.settings.app_env == "production"
            else {
                app.state.settings.frontend_origin,
                "http://127.0.0.1:8000",
                "http://localhost:8000",
            }
        ):
            response = error_response(request, 403, "ORIGIN_DENIED", "Asal permintaan tidak diizinkan.")
        else:
            try:
                if settings.app_env == "production" and request.url.path.startswith("/v1/"):
                    from pantau.rate_limits import consume

                    await run_in_threadpool(consume, app.state.engine, "api-client:" + client, 120, 60)
                response = await call_next(request)
            except ApiError as exc:
                response = error_response(request, exc.status, exc.code, exc.message, exc.retryable)
            except Exception:
                # Never log exception strings: driver/validation errors may carry connection or input values.
                response = error_response(
                    request,
                    500,
                    "INTERNAL_ERROR",
                    "Terjadi kesalahan internal. Gunakan ID penelusuran saat melapor.",
                )
        response.headers["X-Correlation-ID"] = request.state.correlation_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if app.state.settings.app_env == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        route = request.scope.get("route")
        app.state.request_metrics["counts"][str(response.status_code)] += 1
        app.state.request_metrics["latencies"].append(round((perf_counter() - start) * 1000, 1))
        logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "method": request.method,
                    "route": getattr(route, "path", "unmatched"),
                    "status": response.status_code,
                    "duration_ms": round((perf_counter() - start) * 1000, 1),
                    "correlation_id": request.state.correlation_id,
                }
            )
        )
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return error_response(request, exc.status, exc.code, exc.message, exc.retryable)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        response = error_response(
            request,
            422,
            "VALIDATION_ERROR",
            "Periksa isian Anda. Ada nilai wajib, format, atau panjang isian yang tidak sesuai.",
        )
        # Do not echo rejected values (especially access codes). Custom domain messages are fixed text.
        fields = [
            {
                "field": ".".join(str(part) for part in error["loc"] if part != "body"),
                "message": error["msg"]
                if error["type"].startswith("pantau_")
                else "Isian wajib atau format nilainya belum sesuai.",
            }
            for error in exc.errors()
        ]
        payload = json.loads(response.body)
        payload["field_errors"] = fields
        return JSONResponse(status_code=422, content=payload)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        original = getattr(exc, "orig", exc)
        logger.warning(
            json.dumps(
                {
                    "event": "database_error",
                    "exception_type": type(original).__name__,
                    "sqlstate": getattr(original, "sqlstate", None),
                    "correlation_id": getattr(request.state, "correlation_id", ""),
                }
            )
        )
        return error_response(
            request,
            503,
            "DATABASE_UNAVAILABLE",
            "Database belum dapat diakses. Periksa layanan lokal lalu coba lagi.",
            True,
        )

    @app.get("/health/live", summary="Status proses API")
    def live():
        return {"status": "live", "message": "Proses API aktif."}

    @app.get("/v1/public/runtime")
    def public_runtime():
        return {"development_access": app.state.settings.app_env != "production"}

    @app.get("/health/ready", summary="Kesiapan database dan isolasi")
    def ready():
        readiness(app.state.engine)
        return {"status": "ready", "message": "Database dan migrasi fondasi siap."}

    app.include_router(router)
    app.include_router(account_router)
    app.include_router(datasets_router)
    app.include_router(studio_router)
    app.include_router(visualization_router)
    app.include_router(social_router)
    app.include_router(search_router)
    app.include_router(workflow_router)
    app.include_router(monitoring_router)
    app.include_router(scenario_router)
    app.include_router(sentiment_workflow_router)
    app.include_router(lifecycle_router)
    app.include_router(connectors_router)
    app.include_router(recovery_router)
    app.include_router(ai_router)
    app.include_router(assistant_router)
    app.include_router(ml_router)
    app.include_router(dashboard_router)
    app.include_router(project_router)
    app.include_router(project_access_router)
    app.include_router(import_router)
    app.include_router(news_search_router)
    app.include_router(review_router)
    app.include_router(snapshot_router)
    app.include_router(feed_router)
    app.include_router(report_router)
    return app
