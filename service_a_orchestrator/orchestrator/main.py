"""FastAPI ASGI server for VeriCall Orchestrator (Service A)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import importlib
import json
import logging
from pathlib import Path
from typing import Any, AsyncGenerator

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
    UploadFile,
    WebSocket,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from opentelemetry import context as otel_context
from pydantic import BaseModel

from orchestrator.auth import (
    AuthenticatedUser,
    optional_firebase_user,
    require_firebase_user,
)
from orchestrator.auto_audit_packager import (
    AutoPrepareInvalidQueryError,
    build_auto_audit_prepare_plan,
    build_auto_earnings_call_wav,
)
from orchestrator.config import Settings, configure_genai_environment, get_settings
from orchestrator.firestore_repo import AuditRepository, get_audit_repository
from orchestrator.live_interrogator import handle_live_copilot_websocket
from orchestrator.live_market_news_feed import (
    InvalidNewsCategoryError,
    get_live_filings_and_report_news_feed,
)
from orchestrator.live_regulatory_feed import (
    FeedItemNotFoundError,
    InvalidFeedItemIdError,
    InvalidSecTickerError,
    SecTickerNotFoundError,
    SecUpstreamUnavailableError,
    build_statutory_pdf_from_sec_feed,
    fetch_sec_edgar_company_feed,
    get_live_regulatory_tape,
    parse_feed_item_id,
    resolve_registry_bundle_download,
    search_regulatory_filings,
)
from orchestrator.security import DlpRedactingLogFilter, screen_audit_inputs
from orchestrator.storage_and_cache import (
    build_http_range_response,
    detect_audio_mime_type,
    extract_pdf_pages_and_forensics,
    load_audit_media_bytes,
    persist_and_upload_audit_media,
    resolve_showcase_dataset_bundle,
)
from orchestrator.tasks_worker import (
    CloudTaskRunAuditPayload,
    dispatch_audit_job,
    run_queued_audit_worker,
)
from orchestrator.workflow import execute_forensic_audit_pipeline
from vericall_shared.hashing import deterministic_id
from vericall_shared.otel import (
    extract_trace_context,
    get_tracer,
    inject_trace_headers,
    setup_otel,
)
from vericall_shared.schemas import AuditReport, DatasetKey

logger = logging.getLogger(__name__)


class FeedbackSubmission(BaseModel):
    """Reviewer feedback tag submission body."""

    tag: str
    card_id: str = "general"
    note: str | None = None


def _configure_logging() -> None:
    dlp_filter = DlpRedactingLogFilter()
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )
    for handler in root_logger.handlers:
        if not any(isinstance(f, DlpRedactingLogFilter) for f in handler.filters):
            handler.addFilter(dlp_filter)
    orchestrator_logger = logging.getLogger("orchestrator")
    if not any(isinstance(f, DlpRedactingLogFilter) for f in orchestrator_logger.filters):
        orchestrator_logger.addFilter(dlp_filter)


@asynccontextmanager
async def _lifespan(app_instance: FastAPI) -> AsyncGenerator[None, None]:
    _configure_logging()
    cfg = configure_genai_environment()
    setup_otel(cfg.SERVICE_NAME, project_id=cfg.GCP_PROJECT_ID)
    yield


def create_app() -> FastAPI:
    _configure_logging()
    cfg = configure_genai_environment()
    setup_otel(cfg.SERVICE_NAME, project_id=cfg.GCP_PROJECT_ID)

    fastapi_app = FastAPI(
        title="VeriCall Institutional Forensic Orchestrator (Service A)",
        version="0.1.0",
        lifespan=_lifespan,
    )

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET", "HEAD", "POST", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=[
            "Accept-Ranges",
            "Content-Range",
            "Content-Length",
            "Content-Type",
            "Content-Disposition",
            "traceparent",
        ],
    )

    @fastapi_app.middleware("http")
    async def otel_traceparent_middleware(request: Request, call_next: Any) -> Response:
        parent_ctx = extract_trace_context(request.headers)
        token = otel_context.attach(parent_ctx)
        tracer = get_tracer("vericall.http")
        try:
            with tracer.start_as_current_span(f"{request.method} {request.url.path}"):
                response: Response = await call_next(request)
                out_headers = inject_trace_headers()
                if "traceparent" in out_headers:
                    response.headers["traceparent"] = out_headers["traceparent"]
                return response
        finally:
            otel_context.detach(token)

    # ------------------------------------------------------------------
    # 1. Health & Readiness
    # ------------------------------------------------------------------

    @fastapi_app.get("/api/healthz")
    @fastapi_app.get("/healthz")
    async def healthz(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
        return {
            "status": "ok",
            "service": settings.SERVICE_NAME,
            "project_id": settings.GCP_PROJECT_ID,
            "extraction_model": settings.EXTRACTION_MODEL,
            "reasoning_model": settings.REASONING_MODEL,
            "live_model": settings.LIVE_MODEL,
            "model_armor_configured": bool(settings.resolved_model_armor_template),
        }

    # ------------------------------------------------------------------
    # 1B. Real-Time Public Regulatory Data Feeds (SEC EDGAR XBRL & Registry Tape)
    # ------------------------------------------------------------------

    @fastapi_app.get("/api/feeds/live-tape")
    async def live_regulatory_tape() -> dict[str, Any]:
        return get_live_regulatory_tape()

    @fastapi_app.get("/api/feeds/search")
    async def search_filings_feed(
        q: str = "",
        limit: int = 15,
        settings: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        sec_client = getattr(fastapi_app.state, "sec_feed_http_client", None)
        return await search_regulatory_filings(
            q,
            limit=limit,
            datasets_dir=settings.datasets_dir,
            client=sec_client,
        )

    @fastapi_app.get("/api/feeds/files/pdf")
    async def download_feed_pdf(
        item_id: str = "",
        settings: Settings = Depends(get_settings),
    ) -> Response:
        try:
            kind_prefix, target_key = parse_feed_item_id(item_id)
        except (InvalidFeedItemIdError, InvalidSecTickerError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        if kind_prefix == "registry":
            try:
                pdf_bytes, mime_type, filename = resolve_registry_bundle_download(
                    target_key,
                    kind="pdf",
                    datasets_dir=settings.datasets_dir,
                )
            except FeedItemNotFoundError as exc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=str(exc),
                ) from exc
            return Response(
                content=pdf_bytes,
                media_type=mime_type,
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                    "Cache-Control": "no-store",
                },
            )

        sec_client = getattr(fastapi_app.state, "sec_feed_http_client", None)
        try:
            sec_feed = await fetch_sec_edgar_company_feed(target_key, client=sec_client)
        except InvalidSecTickerError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except SecTickerNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except SecUpstreamUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

        pdf_bytes = build_statutory_pdf_from_sec_feed(sec_feed)
        safe_ticker = str(sec_feed.get("ticker") or target_key).strip().upper()
        safe_filename = f"{safe_ticker}_SEC_EDGAR_Statutory_Filing.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_filename}"',
                "Cache-Control": "no-store",
            },
        )

    @fastapi_app.get("/api/feeds/files/audio")
    async def download_feed_audio(
        item_id: str = "",
        settings: Settings = Depends(get_settings),
    ) -> Response:
        try:
            kind_prefix, target_key = parse_feed_item_id(item_id)
        except (InvalidFeedItemIdError, InvalidSecTickerError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        if kind_prefix == "sec":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"No bundled earnings-call audio exists for live SEC EDGAR item 'sec:{target_key}'."
                ),
            )

        try:
            audio_bytes, mime_type, filename = resolve_registry_bundle_download(
                target_key,
                kind="audio",
                datasets_dir=settings.datasets_dir,
            )
        except FeedItemNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc

        return Response(
            content=audio_bytes,
            media_type=mime_type,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    @fastapi_app.get("/api/feeds/sec-edgar/lookup")
    async def lookup_sec_edgar_feed(ticker: str = "") -> dict[str, Any]:
        sec_client = getattr(fastapi_app.state, "sec_feed_http_client", None)
        try:
            return await fetch_sec_edgar_company_feed(ticker, client=sec_client)
        except InvalidSecTickerError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except SecTickerNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except SecUpstreamUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

    @fastapi_app.get("/api/feeds/news")
    async def live_filings_and_report_news(
        category: str = "ALL",
        q: str = "",
        limit: int = 24,
    ) -> dict[str, Any]:
        sec_client = getattr(fastapi_app.state, "sec_feed_http_client", None)
        try:
            return await get_live_filings_and_report_news_feed(
                category=category,
                query=q,
                limit=limit,
                client=sec_client,
            )
        except InvalidNewsCategoryError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    @fastapi_app.get("/api/feeds/company-brief")
    async def company_latest_filing_brief(
        q: str = "",
        settings: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        sec_client = getattr(fastapi_app.state, "sec_feed_http_client", None)
        company_filing_brief: Any = importlib.import_module("orchestrator.company_filing_brief")
        invalid_err: type[BaseException] = getattr(
            company_filing_brief,
            "CompanyBriefInvalidQueryError",
            ValueError,
        )
        not_found_err: type[BaseException] = getattr(
            company_filing_brief,
            "CompanyBriefNotFoundError",
            LookupError,
        )
        upstream_err: type[BaseException] = getattr(
            company_filing_brief,
            "CompanyBriefUpstreamError",
            RuntimeError,
        )
        try:
            result: dict[str, Any] = await company_filing_brief.get_company_latest_filing_brief(
                q,
                client=sec_client,
                datasets_dir=settings.datasets_dir,
            )
            return result
        except invalid_err as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except not_found_err as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except upstream_err as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

    @fastapi_app.get("/api/feeds/auto-prepare")
    async def auto_prepare_company_audit(
        q: str = "",
        settings: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        sec_client = getattr(fastapi_app.state, "sec_feed_http_client", None)
        try:
            return await build_auto_audit_prepare_plan(
                q,
                client=sec_client,
                datasets_dir=settings.datasets_dir,
            )
        except AutoPrepareInvalidQueryError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    @fastapi_app.get("/api/feeds/files/auto-audio")
    async def download_auto_earnings_call_audio(
        ticker: str = "",
        quote: str = "",
    ) -> Response:
        sec_client = getattr(fastapi_app.state, "sec_feed_http_client", None)
        try:
            wav_bytes, media_type, filename = await build_auto_earnings_call_wav(
                ticker,
                custom_quote=quote,
                client=sec_client,
            )
        except (AutoPrepareInvalidQueryError, InvalidSecTickerError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        return Response(
            content=wav_bytes,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    # ------------------------------------------------------------------
    # 2. List & Fetch Audits (Public Showcase + Authenticated Owner Audits)
    # ------------------------------------------------------------------

    @fastapi_app.get("/api/audits")
    async def list_audits(
        user: AuthenticatedUser | None = Depends(optional_firebase_user),
        repo: AuditRepository = Depends(get_audit_repository),
    ) -> dict[str, Any]:
        viewer_uid = user.uid if user is not None else None
        audits = await repo.list_audits(viewer_uid=viewer_uid)
        return {
            "audits": [a.model_dump(mode="json") for a in audits],
            "count": len(audits),
        }

    @fastapi_app.get("/api/audits/{audit_id}")
    async def get_audit(
        audit_id: str,
        user: AuthenticatedUser | None = Depends(optional_firebase_user),
        repo: AuditRepository = Depends(get_audit_repository),
    ) -> dict[str, Any]:
        report = await repo.get_audit_report(audit_id)
        if report is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Audit '{audit_id}' not found.",
            )

        # Unauthenticated GETs are permitted ONLY on showcase audits
        if not report.is_showcase:
            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required to view non-showcase audit reports.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            if report.owner_uid != user.uid:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to access this audit report.",
                )

        return report.model_dump(mode="json")

    # ------------------------------------------------------------------
    # 3. Trigger Live Forensic Audit (JSON or Multipart Form-Data)
    # ------------------------------------------------------------------

    @fastapi_app.post("/api/audits/run")
    async def run_audit(
        request: Request,
        user: AuthenticatedUser = Depends(require_firebase_user),
        repo: AuditRepository = Depends(get_audit_repository),
        settings: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        content_type = (request.headers.get("content-type") or "").lower()

        dataset_key_raw = "US_10Q"
        mode = "thorough"
        company_name = ""
        ticker = ""
        fiscal_period = ""
        custom_prompt = ""
        async_dispatch = False
        use_live_sec_feed = False
        uploaded_pdf_bytes: bytes | None = None
        uploaded_audio_bytes: bytes | None = None
        audio_filename = "audio.wav"

        if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
            form = await request.form()
            dataset_key_raw = str(form.get("dataset_key") or "US_10Q").strip().upper()
            mode = str(form.get("mode") or "thorough").strip().lower()
            company_name = str(form.get("company_name") or "").strip()
            ticker = str(form.get("ticker") or "").strip()
            fiscal_period = str(form.get("fiscal_period") or "").strip()
            custom_prompt = str(form.get("custom_prompt") or form.get("notes") or "").strip()
            async_dispatch = str(form.get("async") or "").strip().lower() in ("1", "true", "yes")
            use_live_sec_feed = str(form.get("use_live_sec_feed") or "").strip().lower() in (
                "1",
                "true",
                "yes",
                "on",
            )

            pdf_upload = form.get("pdf_file")
            if pdf_upload is not None and (
                isinstance(pdf_upload, UploadFile) or hasattr(pdf_upload, "read")
            ):
                raw_pdf = await pdf_upload.read()  # type: ignore[union-attr]
                if not raw_pdf:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Uploaded pdf_file cannot be empty (0 bytes).",
                    )
                uploaded_pdf_bytes = raw_pdf

            audio_upload = form.get("audio_file")
            if audio_upload is not None and (
                isinstance(audio_upload, UploadFile) or hasattr(audio_upload, "read")
            ):
                raw_audio = await audio_upload.read()  # type: ignore[union-attr]
                if not raw_audio:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Uploaded audio_file cannot be empty (0 bytes).",
                    )
                uploaded_audio_bytes = raw_audio
                audio_filename = getattr(audio_upload, "filename", None) or "audio.wav"
        else:
            raw_body = await request.body()
            if not raw_body.strip():
                body: Any = {}
            else:
                try:
                    body = json.loads(raw_body)
                except Exception as exc:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Malformed JSON request body.",
                    ) from exc
                if not isinstance(body, dict):
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="JSON request body must be a JSON object.",
                    )
            if isinstance(body, dict):
                dataset_key_raw = str(body.get("dataset_key") or "US_10Q").strip().upper()
                mode = str(body.get("mode") or "thorough").strip().lower()
                company_name = str(body.get("company_name") or "").strip()
                ticker = str(body.get("ticker") or "").strip()
                fiscal_period = str(body.get("fiscal_period") or "").strip()
                custom_prompt = str(body.get("custom_prompt") or body.get("notes") or "").strip()
                async_dispatch = bool(body.get("async", False))
                raw_sec_flag = body.get("use_live_sec_feed", False)
                use_live_sec_feed = (
                    raw_sec_flag
                    if isinstance(raw_sec_flag, bool)
                    else str(raw_sec_flag).strip().lower() in ("1", "true", "yes", "on")
                )

        if dataset_key_raw not in ("US_10Q", "SEBI_LODR", "IPO_DRHP"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid dataset_key {dataset_key_raw!r}. Must be US_10Q, SEBI_LODR, or IPO_DRHP.",
            )
        dataset_key: DatasetKey = dataset_key_raw  # type: ignore[assignment]
        if mode not in ("fast", "thorough"):
            mode = "thorough"

        if use_live_sec_feed and uploaded_pdf_bytes is None and ticker:
            sec_client = getattr(fastapi_app.state, "sec_feed_http_client", None)
            try:
                sec_feed = await fetch_sec_edgar_company_feed(ticker, client=sec_client)
            except InvalidSecTickerError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc
            except SecTickerNotFoundError as exc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=str(exc),
                ) from exc
            except SecUpstreamUnavailableError as exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=str(exc),
                ) from exc

            uploaded_pdf_bytes = build_statutory_pdf_from_sec_feed(sec_feed)
            sec_form = str(sec_feed.get("form") or "10-Q")
            sec_period_date = str(sec_feed.get("report_date") or sec_feed.get("filing_date") or "")
            company_name = company_name or str(sec_feed.get("company_name") or "")
            fiscal_period = fiscal_period or (
                f"{sec_form} ({sec_period_date})" if sec_period_date else sec_form
            )
            if (
                uploaded_audio_bytes is None
                and not settings.ADK_EVAL_MODE
                and ticker.strip().upper() not in {"HPQ", "INFY", "FRACTAL", "LSCC", "DIXON", "ATHER"}
            ):
                uploaded_audio_bytes, _, audio_filename = await build_auto_earnings_call_wav(
                    ticker,
                    custom_quote=custom_prompt,
                    client=sec_client,
                )

        # Resolve showcase dataset bundle as defaults if custom PDF or audio wasn't uploaded
        bundle = resolve_showcase_dataset_bundle(dataset_key, settings=settings)
        company_name = company_name or str(bundle.get("company_name") or "")
        ticker = ticker or str(bundle.get("ticker") or "")
        fiscal_period = fiscal_period or str(bundle.get("fiscal_period") or "")

        showcase_media_dir = settings.datasets_dir / "showcase_media" / f"showcase_{dataset_key.lower()}"

        if uploaded_pdf_bytes is None:
            if not settings.ADK_EVAL_MODE:
                sc_pdf = showcase_media_dir / "filing.pdf"
                if sc_pdf.is_file():
                    uploaded_pdf_bytes = sc_pdf.read_bytes()
            if uploaded_pdf_bytes is None:
                pdf_path: Path | None = bundle.get("pdf_resolved_path")
                if not pdf_path or not pdf_path.is_file():
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"No pdf_file uploaded and local dataset PDF for {dataset_key} not found.",
                    )
                uploaded_pdf_bytes = pdf_path.read_bytes()

        if uploaded_audio_bytes is None:
            if not settings.ADK_EVAL_MODE:
                for sc_audio_name in ("audio.mp3", "audio.wav"):
                    sc_audio = showcase_media_dir / sc_audio_name
                    if sc_audio.is_file():
                        uploaded_audio_bytes = sc_audio.read_bytes()
                        audio_filename = sc_audio.name
                        break
            if uploaded_audio_bytes is None:
                audio_path: Path | None = bundle.get("audio_resolved_path")
                if not audio_path or not audio_path.is_file():
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"No audio_file uploaded and local dataset audio for {dataset_key} not found.",
                    )
                uploaded_audio_bytes = audio_path.read_bytes()
                audio_filename = audio_path.name

        try:
            pdf_forensics = extract_pdf_pages_and_forensics(uploaded_pdf_bytes)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid or corrupted PDF payload: {exc}",
            ) from exc

        if custom_prompt.strip():
            pre_screen = await screen_audit_inputs(
                pdf_forensics.combined_paginated_text,
                custom_user_input=custom_prompt,
                pdf_hidden_text_alerts=pdf_forensics.hidden_text_alerts,
                settings=settings,
            )
            if pre_screen.status == "BLOCKED":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=pre_screen.blocked_reason
                    or "Audit input blocked by Model Armor security policy.",
                )

        audit_id = deterministic_id(f"audit_{dataset_key.lower()}")

        if async_dispatch:
            audio_mime = detect_audio_mime_type(audio_filename, uploaded_audio_bytes)
            persist_and_upload_audit_media(
                audit_id,
                pdf_bytes=uploaded_pdf_bytes,
                audio_bytes=uploaded_audio_bytes,
                audio_mime_type=audio_mime,
                settings=settings,
            )
            task_payload = CloudTaskRunAuditPayload(
                audit_id=audit_id,
                dataset_key=dataset_key,
                owner_uid=user.uid,
                mode=mode,
                company_name=company_name,
                ticker=ticker,
                fiscal_period=fiscal_period,
                audio_filename=audio_filename,
            )
            task_ref = await dispatch_audit_job(
                task_payload,
                repository=repo,
                settings=settings,
            )
            return {
                "audit_id": audit_id,
                "status": "RUNNING",
                "task_ref": task_ref,
                "stream_url": f"/api/audits/{audit_id}/stream",
            }

        try:
            workflow_overrides: dict[str, Any] = dict(
                getattr(fastapi_app.state, "workflow_overrides", {})
            )
            if "allow_local_math_fallback" not in workflow_overrides and (
                settings.VERICALL_USE_MEMORY_STORE
                or settings.SERVICE_B_URL.strip()
                .lower()
                .startswith(("http://localhost", "http://127.0.0.1", "http://0.0.0.0"))
            ):
                workflow_overrides["allow_local_math_fallback"] = True
            report = await execute_forensic_audit_pipeline(
                dataset_key=dataset_key,
                pdf_bytes=uploaded_pdf_bytes,
                audio_bytes=uploaded_audio_bytes,
                audio_filename=audio_filename,
                audit_id=audit_id,
                owner_uid=user.uid,
                is_showcase=False,
                mode=mode,
                company_name=company_name,
                ticker=ticker,
                fiscal_period=fiscal_period,
                custom_user_prompt=custom_prompt,
                repository=repo,
                settings=settings,
                **workflow_overrides,
            )
            return report.model_dump(mode="json")
        except (PermissionError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    # ------------------------------------------------------------------
    # 4. Live SSE Pipeline Stage Stream (/api/audits/{audit_id}/stream)
    # ------------------------------------------------------------------

    @fastapi_app.get("/api/audits/{audit_id}/stream")
    async def stream_audit_stages(
        audit_id: str,
        request: Request,
        user: AuthenticatedUser | None = Depends(optional_firebase_user),
        repo: AuditRepository = Depends(get_audit_repository),
    ) -> StreamingResponse:
        existing_report = await repo.get_audit_report(audit_id)
        if existing_report is not None and not existing_report.is_showcase:
            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required to stream non-showcase audit events.",
                )
            if existing_report.owner_uid != user.uid:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Forbidden stream access.",
                )
        elif existing_report is None and user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required to stream in-flight audit events.",
            )

        async def _event_generator() -> AsyncGenerator[str, None]:
            # Replay recorded stages first
            for evt in repo.get_recorded_stage_events(audit_id):
                yield f"event: stage\ndata: {evt.model_dump_json()}\n\n"

            settled = await repo.get_audit_report(audit_id)
            if settled is not None:
                yield f"event: complete\ndata: {settled.model_dump_json()}\n\n"
                return

            sub_queue = repo.subscribe(audit_id)
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        envelope = await asyncio.wait_for(sub_queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue

                    evt_name = envelope.get("event", "stage")
                    evt_data = json.dumps(envelope.get("data", {}))
                    yield f"event: {evt_name}\ndata: {evt_data}\n\n"
                    if evt_name == "complete":
                        break
            finally:
                repo.unsubscribe(audit_id, sub_queue)

        return StreamingResponse(
            _event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # ------------------------------------------------------------------
    # 5. HTTP Range-Capable Media Streaming (/api/audits/{audit_id}/media/{kind})
    # ------------------------------------------------------------------

    @fastapi_app.api_route(
        "/api/audits/{audit_id}/media/{kind}",
        methods=["GET", "HEAD"],
    )
    async def stream_audit_media(
        audit_id: str,
        kind: str,
        request: Request,
        user: AuthenticatedUser | None = Depends(optional_firebase_user),
        repo: AuditRepository = Depends(get_audit_repository),
        settings: Settings = Depends(get_settings),
    ) -> Response:
        report = await repo.get_audit_report(audit_id)
        is_showcase_id = audit_id.lower().startswith(("showcase_", "showcase-"))

        if report is not None:
            if not report.is_showcase:
                if user is None:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Authentication required for private audit media.",
                    )
                if report.owner_uid != user.uid:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Forbidden media access.",
                    )
            ds_key: DatasetKey | None = report.dataset_key
        else:
            if not is_showcase_id and user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required.",
                )
            ds_key = None

        media_bytes, mime_type, filename = load_audit_media_bytes(
            audit_id,
            kind.lower(),
            dataset_key=ds_key,
            settings=settings,
        )
        return build_http_range_response(
            request,
            data=media_bytes,
            media_type=mime_type,
            filename=filename,
        )

    # ------------------------------------------------------------------
    # 6. Reviewer Feedback Tags (/api/audits/{audit_id}/feedback)
    # ------------------------------------------------------------------

    @fastapi_app.post("/api/audits/{audit_id}/feedback")
    async def submit_feedback(
        audit_id: str,
        payload: FeedbackSubmission,
        user: AuthenticatedUser = Depends(require_firebase_user),
        repo: AuditRepository = Depends(get_audit_repository),
    ) -> dict[str, Any]:
        existing_report = await repo.get_audit_report(audit_id)
        if existing_report is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Audit '{audit_id}' not found.",
            )
        if not existing_report.is_showcase and existing_report.owner_uid != user.uid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: cannot submit feedback on another user's private audit.",
            )
        counts = await repo.record_feedback(
            audit_id,
            tag=payload.tag,
            author_uid=user.uid,
            card_id=payload.card_id,
            note=payload.note,
        )
        return {
            "audit_id": audit_id,
            "tag": payload.tag.strip(),
            "card_id": payload.card_id,
            "feedback_counts": counts,
        }

    # ------------------------------------------------------------------
    # 7. Internal Cloud Tasks Worker Endpoint (/internal/tasks/run-audit)
    # ------------------------------------------------------------------

    @fastapi_app.post("/internal/tasks/run-audit")
    async def internal_cloud_task_worker(
        payload: CloudTaskRunAuditPayload,
        request: Request,
        repo: AuditRepository = Depends(get_audit_repository),
        settings: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        task_secret = request.headers.get("X-VeriCall-Task-Secret", "")
        has_cloudtasks_header = bool(request.headers.get("X-CloudTasks-TaskName"))
        if task_secret != settings.INTERNAL_TASK_SECRET and not has_cloudtasks_header:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized internal Cloud Tasks invocation.",
            )

        report: AuditReport = await run_queued_audit_worker(
            payload,
            repository=repo,
            settings=settings,
        )
        return {"status": "COMPLETED", "audit_id": report.audit_id}

    # ------------------------------------------------------------------
    # 8. Live Bidirectional Voice Copilot WebSocket (/api/audits/{audit_id}/live)
    # ------------------------------------------------------------------

    @fastapi_app.websocket("/api/audits/{audit_id}/live")
    async def live_copilot_ws(
        websocket: WebSocket,
        audit_id: str,
    ) -> None:
        repo = get_audit_repository()
        settings = get_settings()
        live_override = getattr(fastapi_app.state, "live_stream_override", None)
        await handle_live_copilot_websocket(
            websocket,
            audit_id=audit_id,
            repository=repo,
            settings=settings,
            live_stream_override=live_override,
        )

    return fastapi_app


app = create_app()
