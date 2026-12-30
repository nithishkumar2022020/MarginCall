"""Zero-Trust OIDC service-to-service auth and Firebase / Azure Entra JWT user auth dependencies."""

from __future__ import annotations

import base64
import importlib
import json
import logging
import re
import time
from typing import Any, Generator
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

_AZURE_GUEST_UID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{5,63}$")


class AuthenticatedUser(BaseModel):
    """Verified principal (Firebase Anonymous/Google user or Azure Guest/Entra principal)."""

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
    """httpx Auth flow minting fresh Google OIDC or Azure Managed Identity tokens + W3C traceparent.

    - ``CLOUD_PROVIDER == "gcp"`` (default): when ``service_b_url`` (or the outgoing request URL)
      uses ``https://``, mints a fresh OIDC identity token via ``google.oauth2.id_token.fetch_id_token``
      scoped to Service B's Cloud Run origin audience so IAM ``roles/run.invoker`` succeeds under
      Zero-Trust ``--no-allow-unauthenticated``.
    - ``CLOUD_PROVIDER == "azure"``: mints a bearer token via
      ``azure.identity.DefaultAzureCredential().get_token(scope)`` (falling back gracefully with a
      warning when running locally without Managed Identity) and attaches ``X-VeriCall-Internal-Secret``.
    - Always injects W3C ``traceparent`` headers for distributed trace correlation.
    """

    def __init__(self, service_b_url: str, settings: Settings | None = None) -> None:
        self.service_b_url = service_b_url.strip()
        self.audience = _extract_origin(self.service_b_url)
        self._settings = settings

    def _mint_oidc_token(self, target_origin: str) -> str:
        audience = self.audience if self.audience.startswith("https://") else target_origin
        return google_id_token.fetch_id_token(GoogleAuthRequest(), audience)

    def _mint_azure_bearer_token(self, cfg: Settings) -> str | None:
        scope = cfg.AZURE_SERVICE_B_SCOPE.strip() or "https://management.azure.com/.default"
        try:
            azure_identity: Any = importlib.import_module("azure.identity")
            credential = azure_identity.DefaultAzureCredential()
            access_token = credential.get_token(scope)
            token_val = str(getattr(access_token, "token", "") or "").strip()
            return token_val or None
        except Exception as exc:
            logger.warning(
                "Azure Managed Identity token minting skipped for Service B (scope=%s): %s",
                scope,
                exc,
            )
            return None

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        # 1. Propagate W3C traceparent + tracestate across Service A -> Service B boundary
        existing_headers = dict(request.headers)
        traced_headers = inject_trace_headers(existing_headers)
        for key, value in traced_headers.items():
            if key.lower() in ("traceparent", "tracestate"):
                request.headers[key] = value

        cfg = self._settings or get_settings()
        is_https_target = (
            self.service_b_url.lower().startswith("https://") or request.url.scheme.lower() == "https"
        )

        if cfg.CLOUD_PROVIDER == "azure":
            if cfg.INTERNAL_TASK_SECRET.strip():
                request.headers["X-VeriCall-Internal-Secret"] = cfg.INTERNAL_TASK_SECRET.strip()
            if is_https_target or bool(cfg.AZURE_SERVICE_B_SCOPE.strip()):
                azure_token = self._mint_azure_bearer_token(cfg)
                if azure_token:
                    request.headers["Authorization"] = f"Bearer {azure_token}"
            yield request
            return

        # 2. Mint fresh Google OIDC ID token when calling HTTPS private Cloud Run Service B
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


def _decode_jwt_segment(segment: str) -> dict[str, Any]:
    padded = segment + "=" * (-len(segment) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("JWT segment is not a JSON object.")
    return parsed


def _verify_azure_token(raw_token: str, cfg: Settings) -> AuthenticatedUser:
    """Verify Azure Guest token (`azguest:<uid>`) or Microsoft Entra ID JWT."""
    if raw_token.startswith("azguest:"):
        if not cfg.AZURE_ALLOW_GUEST_TOKENS:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Azure guest authentication is disabled.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        guest_uid = raw_token.split(":", 1)[1].strip()
        if not _AZURE_GUEST_UID_RE.fullmatch(guest_uid):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Malformed Azure guest token UID (expected 6..64 alphanumeric/hyphen chars).",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return AuthenticatedUser(
            uid=guest_uid,
            email=None,
            sign_in_provider="azure_guest",
        )

    tenant_id = cfg.AZURE_ENTRA_TENANT_ID.strip()
    if tenant_id:
        parts = raw_token.split(".")
        if len(parts) != 3 or not all(p.strip() for p in parts):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Malformed Microsoft Entra ID JWT.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            _decode_jwt_segment(parts[0])
            claims = _decode_jwt_segment(parts[1])
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Microsoft Entra ID JWT encoding.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        issuer = str(claims.get("iss") or "").strip()
        tid_claim = str(claims.get("tid") or "").strip()
        if tenant_id not in issuer and tid_claim != tenant_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Entra JWT tenant mismatch.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        expected_client_id = cfg.AZURE_ENTRA_CLIENT_ID.strip()
        if expected_client_id:
            aud_claim = claims.get("aud")
            allowed_auds = {expected_client_id, f"api://{expected_client_id}"}
            aud_ok = (
                aud_claim in allowed_auds
                if isinstance(aud_claim, str)
                else isinstance(aud_claim, list) and bool(set(map(str, aud_claim)) & allowed_auds)
            )
            if not aud_ok:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Entra JWT audience mismatch.",
                    headers={"WWW-Authenticate": "Bearer"},
                )

        exp_val = claims.get("exp")
        if exp_val is not None:
            try:
                if int(exp_val) < int(time.time()) - 60:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Expired Microsoft Entra ID token.",
                        headers={"WWW-Authenticate": "Bearer"},
                    )
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Malformed Entra JWT exp claim.",
                    headers={"WWW-Authenticate": "Bearer"},
                ) from exc

        uid = str(claims.get("oid") or claims.get("sub") or "").strip()
        if not uid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Entra token missing oid/sub claim.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        email = claims.get("preferred_username") or claims.get("email") or claims.get("upn")
        return AuthenticatedUser(
            uid=uid,
            email=str(email) if email else None,
            sign_in_provider="azure_entra_id",
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired Azure authentication token.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _extract_azure_easyauth_principal(headers: Any) -> AuthenticatedUser | None:
    """Extract principal injected by Azure Container Apps EasyAuth ingress sidecar if present."""
    principal_id = str(headers.get("X-MS-CLIENT-PRINCIPAL-ID") or "").strip()
    if not principal_id:
        return None
    principal_name = str(headers.get("X-MS-CLIENT-PRINCIPAL-NAME") or "").strip() or None
    return AuthenticatedUser(
        uid=principal_id,
        email=principal_name,
        sign_in_provider="azure_easyauth",
    )


def verify_firebase_jwt(token: str, settings: Settings | None = None) -> AuthenticatedUser:
    """Verify Firebase ID token (GCP) or Azure Guest / Entra JWT token (Azure)."""
    cfg = settings or get_settings()
    clean_token = (token or "").strip()
    if not clean_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Empty authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if cfg.CLOUD_PROVIDER == "azure":
        return _verify_azure_token(clean_token, cfg)

    ensure_firebase_initialized(cfg)
    try:
        decoded = firebase_auth.verify_id_token(clean_token, check_revoked=False)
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
    """Return verified user when valid token is supplied, or None for public showcase GETs."""
    token = extract_bearer_or_query_token(
        request.headers.get("Authorization"),
        request.query_params.get("token"),
    )
    if not token:
        if settings.CLOUD_PROVIDER == "azure":
            return _extract_azure_easyauth_principal(request.headers)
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
    """Require a valid Firebase or Azure token (401 if missing/invalid)."""
    token = extract_bearer_or_query_token(
        request.headers.get("Authorization"),
        request.query_params.get("token"),
    )
    if not token:
        if settings.CLOUD_PROVIDER == "azure":
            easyauth_user = _extract_azure_easyauth_principal(request.headers)
            if easyauth_user is not None:
                return easyauth_user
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
    """Verify Firebase or Azure JWT on Live Copilot WebSocket (?token= or Authorization header)."""
    cfg = settings or get_settings()
    token = extract_bearer_or_query_token(
        websocket.headers.get("Authorization"),
        websocket.query_params.get("token"),
    )
    if not token:
        if cfg.CLOUD_PROVIDER == "azure":
            easyauth_user = _extract_azure_easyauth_principal(websocket.headers)
            if easyauth_user is not None:
                return easyauth_user
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="WebSocket authentication token required (?token=<firebase_jwt>).",
        )
    return verify_firebase_jwt(token, settings=cfg)
