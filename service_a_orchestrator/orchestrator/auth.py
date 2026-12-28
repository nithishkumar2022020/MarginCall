"""Zero-Trust OIDC service-to-service auth and Firebase JWT user auth dependencies."""

from __future__ import annotations

import logging
from typing import Generator
from urllib.parse import urlparse

import firebase_admin
import httpx
from fastapi import Depends, HTTPException, Request, WebSocket, status
from firebase_admin import auth as firebase_auth
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token as google_id_token
from pydantic import BaseModel

from orchestrator.config import Settings, get_settings
from vericall_shared.otel import inject_trace_headers

logger = logging.getLogger(__name__)


class AuthenticatedUser(BaseModel):
    """Verified Firebase principal (Anonymous institutional guest or Google user)."""

    uid: str
    email: str | None = None
    sign_in_provider: str = "unknown"


def _extract_origin(url: str) -> str:
    """Extract scheme://host[:port] audience root for Cloud Run OIDC ID tokens."""
    parsed = urlparse(url.strip())
    if not parsed.scheme or not parsed.netloc:
        return url.strip().rstrip("/")
    return f"{parsed.scheme}://{parsed.netloc}"


class GoogleIdTokenAuth(httpx.Auth):
    """httpx Auth flow minting fresh Google OIDC ID tokens + W3C traceparent headers.

    When ``service_b_url`` (or the outgoing request URL) uses ``https://``, mints a
    fresh OIDC identity token via ``google.oauth2.id_token.fetch_id_token`` scoped to
    Service B's Cloud Run origin audience so IAM ``roles/run.invoker`` succeeds under
    Zero-Trust ``--no-allow-unauthenticated``. Always injects W3C ``traceparent``
    headers for distributed Cloud Trace correlation.
    """

    def __init__(self, service_b_url: str) -> None:
        self.service_b_url = service_b_url.strip()
        self.audience = _extract_origin(self.service_b_url)

    def _mint_oidc_token(self, target_origin: str) -> str:
        audience = self.audience if self.audience.startswith("https://") else target_origin
        return google_id_token.fetch_id_token(GoogleAuthRequest(), audience)

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        # 1. Propagate W3C traceparent + tracestate across Service A -> Service B boundary
        existing_headers = dict(request.headers)
        traced_headers = inject_trace_headers(existing_headers)
        for key, value in traced_headers.items():
            if key.lower() in ("traceparent", "tracestate"):
                request.headers[key] = value

        # 2. Mint fresh Google OIDC ID token when calling HTTPS private Cloud Run Service B
        is_https_target = (
            self.service_b_url.lower().startswith("https://") or request.url.scheme.lower() == "https"
        )
        if is_https_target:
            raw_netloc = request.url.netloc
            netloc_str = raw_netloc.decode("ascii") if isinstance(raw_netloc, bytes) else str(raw_netloc)
            target_origin = f"{request.url.scheme}://{netloc_str}"
            token = self._mint_oidc_token(target_origin)
            request.headers["Authorization"] = f"Bearer {token}"

        yield request


def ensure_firebase_initialized(settings: Settings | None = None) -> None:
    """Idempotently initialize Firebase Admin SDK with projectId."""
    try:
        firebase_admin.get_app()
    except ValueError:
        cfg = settings or get_settings()
        firebase_admin.initialize_app(options={"projectId": cfg.GCP_PROJECT_ID})


def extract_bearer_or_query_token(
    authorization_header: str | None,
    query_token: str | None = None,
) -> str | None:
    """Extract JWT token from Authorization: Bearer <token> or ?token= query parameter."""
    if authorization_header:
        parts = authorization_header.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
    if query_token and query_token.strip():
        return query_token.strip()
    return None


def verify_firebase_jwt(token: str, settings: Settings | None = None) -> AuthenticatedUser:
    """Verify Firebase ID token via firebase_admin.auth.verify_id_token."""
    ensure_firebase_initialized(settings)
    try:
        decoded = firebase_auth.verify_id_token(token, check_revoked=False)
    except Exception as exc:
        logger.warning("Firebase JWT verification failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Firebase authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    uid = str(decoded.get("uid") or decoded.get("user_id") or decoded.get("sub") or "").strip()
    if not uid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firebase token missing subject UID.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    firebase_claim = decoded.get("firebase")
    provider = (
        firebase_claim.get("sign_in_provider", "custom")
        if isinstance(firebase_claim, dict)
        else "custom"
    )
    email = decoded.get("email")
    return AuthenticatedUser(
        uid=uid,
        email=str(email) if email else None,
        sign_in_provider=str(provider),
    )


async def optional_firebase_user(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser | None:
    """Return verified Firebase user when valid token is supplied, or None for public showcase GETs."""
    token = extract_bearer_or_query_token(
        request.headers.get("Authorization"),
        request.query_params.get("token"),
    )
    if not token:
        return None
    try:
        return verify_firebase_jwt(token, settings=settings)
    except HTTPException:
        # Allow showcase readers with stale tokens to still fall back as unauthenticated
        # while non-showcase endpoints explicitly enforce user != None.
        return None


async def require_firebase_user(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """Require a valid Firebase Anonymous or Google ID token (401 if missing/invalid)."""
    token = extract_bearer_or_query_token(
        request.headers.get("Authorization"),
        request.query_params.get("token"),
    )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Sign in anonymously or with Google.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verify_firebase_jwt(token, settings=settings)


async def verify_websocket_user(
    websocket: WebSocket,
    settings: Settings | None = None,
) -> AuthenticatedUser:
    """Verify Firebase JWT on Live Copilot WebSocket (?token= or Authorization header)."""
    cfg = settings or get_settings()
    token = extract_bearer_or_query_token(
        websocket.headers.get("Authorization"),
        websocket.query_params.get("token"),
    )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="WebSocket authentication token required (?token=<firebase_jwt>).",
        )
    return verify_firebase_jwt(token, settings=cfg)
