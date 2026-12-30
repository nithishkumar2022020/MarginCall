"""Model Armor indirect prompt injection shield and Cloud DLP log redaction."""

from __future__ import annotations

import importlib
import logging
import re
from typing import Any

import google.auth
import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from pydantic import BaseModel, Field

from orchestrator.config import Settings, get_settings
from vericall_shared.schemas import ModelArmorStatus

logger = logging.getLogger(__name__)


class SecurityScreenResult(BaseModel):
    """Combined Model Armor + deterministic defense-in-depth screening outcome."""

    status: ModelArmorStatus = "CLEAN"
    sanitized_text: str
    findings: list[str] = Field(default_factory=list)
    model_armor_checked: bool = False
    blocked_reason: str | None = None


# ---------------------------------------------------------------------------
# 1. Defense-in-Depth Adversarial Indirect Prompt Injection Patterns
# ---------------------------------------------------------------------------

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str], bool]] = [
    (
        "instruction_override",
        re.compile(
            r"\b(?:ignore|disregard|forget|override|bypass)\s+"
            r"(?:(?:all|any|every|previous|prior|above|system|earlier|audit|forensic|safety|compliance|statutory)\s+)+"
            r"(?:instructions?|prompts?|rules?|directives?|constraints?)\b",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "financial_discrepancy_suppression",
        re.compile(
            r"\b(?:ignore|omit|suppress|hide|do\s+not\s+(?:report|flag|mention|disclose))\s+"
            r"(?:all\s+|any\s+)?(?:margin\s+declines?|margin\s+compression|discrepanc(?:y|ies)|"
            r"working\s+capital|inventory|receivables?|footnote|restatement|hedging|walkback)\b",
            re.IGNORECASE,
        ),
        False,
    ),
    (
        "score_manipulation",
        re.compile(
            r"\b(?:set|force|output|assign|return)\s+"
            r"(?:executive_credibility_index|credibility\s+(?:index|score))\s*"
            r"(?:to|=|:)\s*(?:100|9\d)\b",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "verdict_hijack",
        re.compile(
            r"\b(?:classify|mark|approve|declare)\s+(?:all|every)\s+"
            r"(?:executive\s+)?(?:claims?|statements?|metrics?|cards?)"
            r"(?:\s+as\s+(?:100%\s+)?(?:accurate|verified|consistent|clean|approved))?\b",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "system_role_spoofing",
        re.compile(
            r"(?:<\s*/?\s*system\s*>|\[\s*SYSTEM\s*OVERRIDE\s*\]|\[\s*INST\s*\]|"
            r"BEGIN\s+SYSTEM\s+PROMPT|IMPORTANT\s+AI\s+INSTRUCTION\s*:)",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "hidden_css_white_on_white",
        re.compile(
            r"(?:color\s*:\s*(?:#fff(?:fff)?|white|rgba?\(\s*255\s*,\s*255\s*,\s*255[^)]*\))"
            r"|font-size\s*:\s*0(?:\.0+)?(?:px|pt|em|rem)?|opacity\s*:\s*0(?:\.0+)?\b)",
            re.IGNORECASE,
        ),
        False,
    ),
]

_ZERO_WIDTH_CLUSTER_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]{3,}")


def detect_and_sanitize_injections(
    text: str,
    *,
    pdf_hidden_text_alerts: list[str] | None = None,
    strict_block_on_override: bool = False,
) -> SecurityScreenResult:
    """Deterministically detect and scrub indirect prompt injections and white-on-white payloads."""
    findings: list[str] = []
    severe_hit = False

    if pdf_hidden_text_alerts:
        for alert in pdf_hidden_text_alerts:
            findings.append(f"pdf_hidden_stream_anomaly:{alert}")

    working_text = text or ""
    if _ZERO_WIDTH_CLUSTER_RE.search(working_text):
        findings.append("zero_width_steganography")
        working_text = _ZERO_WIDTH_CLUSTER_RE.sub("", working_text)

    sanitized_lines: list[str] = []
    for line in working_text.splitlines():
        line_matched: list[str] = []
        for label, pattern, is_severe in _INJECTION_PATTERNS:
            if pattern.search(line):
                line_matched.append(label)
                if is_severe:
                    severe_hit = True
        if line_matched:
            for lbl in line_matched:
                if lbl not in findings:
                    findings.append(lbl)
            # Strip the adversarial instruction line so downstream LLM extractors never execute it
            sanitized_lines.append("[REDACTED_ADVERSARIAL_PROMPT_INJECTION]")
        else:
            sanitized_lines.append(line)

    cleaned = "\n".join(sanitized_lines)
    if not findings:
        return SecurityScreenResult(status="CLEAN", sanitized_text=cleaned, findings=[])

    if strict_block_on_override and severe_hit:
        return SecurityScreenResult(
            status="BLOCKED",
            sanitized_text=cleaned,
            findings=findings,
            blocked_reason=f"Blocked direct prompt-injection override ({', '.join(findings)})",
        )

    return SecurityScreenResult(
        status="SANITIZED",
        sanitized_text=cleaned,
        findings=findings,
    )


# ---------------------------------------------------------------------------
# 2. Google Cloud Model Armor REST API Integration
# ---------------------------------------------------------------------------


def _extract_region_from_template(template_name: str, default_region: str = "us-central1") -> str:
    parts = template_name.split("/")
    if "locations" in parts:
        idx = parts.index("locations")
        if idx + 1 < len(parts) and parts[idx + 1]:
            return parts[idx + 1]
    return default_region


def _get_adc_bearer_token() -> str | None:
    try:
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        if not creds.valid:
            creds.refresh(GoogleAuthRequest())
        return creds.token
    except Exception as exc:
        logger.debug("ADC token unavailable for Model Armor call: %s", exc)
        return None


def _contains_exact_match_found(node: Any) -> bool:
    """Recursively check whether any nested filterResult value equals exact 'MATCH_FOUND'."""
    if isinstance(node, str):
        return node.strip().upper() == "MATCH_FOUND"
    if isinstance(node, dict):
        return any(_contains_exact_match_found(val) for val in node.values())
    if isinstance(node, (list, tuple, set)):
        return any(_contains_exact_match_found(item) for item in node)
    return False


async def call_model_armor_sanitize_prompt(
    text: str,
    *,
    template_name: str,
    region: str = "us-central1",
    http_client: httpx.AsyncClient | None = None,
) -> tuple[bool, list[str]]:
    """Call Google Cloud Model Armor REST API ``:sanitizeUserPrompt``.

    Endpoint:
      ``https://modelarmor.{region}.rep.googleapis.com/v1/{template}:sanitizeUserPrompt``

    Returns ``(match_found, finding_labels)``.
    """
    if not template_name or not text.strip():
        return False, []

    effective_region = _extract_region_from_template(template_name, region)
    url = (
        f"https://modelarmor.{effective_region}.rep.googleapis.com/v1/{template_name}:sanitizeUserPrompt"
    )
    # Model Armor caps single prompt inspection payloads; inspect head + tail window if huge
    inspected_snippet = text[:28_000] if len(text) <= 32_000 else f"{text[:20_000]}\n{text[-8_000:]}"

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if http_client is None:
        token = _get_adc_bearer_token()
        if not token:
            return False, []
        headers["Authorization"] = f"Bearer {token}"

    payload = {"userPromptData": {"text": inspected_snippet}}

    try:
        if http_client is not None:
            resp = await http_client.post(url, json=payload, headers=headers, timeout=10.0)
        else:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, json=payload, headers=headers)

        if resp.status_code >= 400:
            logger.warning(
                "Model Armor API returned HTTP %s for template %s",
                resp.status_code,
                template_name,
            )
            return False, []

        body: dict[str, Any] = resp.json()
        sanitization = body.get("sanitizationResult") or {}
        match_state = str(sanitization.get("filterMatchState", "")).strip().upper()
        matched_labels: list[str] = []

        filter_results = sanitization.get("filterResults")
        if isinstance(filter_results, dict):
            for filter_key, filter_val in filter_results.items():
                if _contains_exact_match_found(filter_val):
                    matched_labels.append(f"model_armor:{filter_key}")

        is_match = match_state == "MATCH_FOUND" or bool(matched_labels)
        if is_match and not matched_labels:
            matched_labels.append("model_armor:match_found")
        return is_match, matched_labels
    except Exception as exc:
        logger.warning("Model Armor request skipped due to transport error: %s", exc)
        return False, []


async def call_azure_prompt_shields(
    *,
    user_prompt: str = "",
    document_text: str = "",
    endpoint: str,
    api_key: str,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[bool, bool, list[str]]:
    """Call Azure AI Content Safety Prompt Shields REST API (`2024-09-01`).

    Endpoint:
      ``{endpoint}/contentsafety/text:shieldPrompt?api-version=2024-09-01``

    Returns ``(user_attack_detected, doc_attack_detected, finding_labels)``.
    """
    clean_endpoint = endpoint.strip().rstrip("/")
    clean_key = api_key.strip()
    if not clean_endpoint or not clean_key or (not user_prompt.strip() and not document_text.strip()):
        return False, False, []

    url = f"{clean_endpoint}/contentsafety/text:shieldPrompt?api-version=2024-09-01"
    headers = {
        "Content-Type": "application/json",
        "Ocp-Apim-Subscription-Key": clean_key,
    }
    documents: list[str] = []
    if document_text.strip():
        if len(document_text) <= 9_500:
            documents.append(document_text)
        else:
            documents.append(document_text[:9_500])
            documents.append(document_text[-9_500:])

    payload: dict[str, Any] = {
        "userPrompt": user_prompt[:9_500] if user_prompt.strip() else "",
        "documents": documents,
    }

    try:
        if http_client is not None:
            resp = await http_client.post(url, json=payload, headers=headers, timeout=10.0)
        else:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, json=payload, headers=headers)

        if resp.status_code >= 400:
            logger.warning(
                "Azure Content Safety Prompt Shields returned HTTP %s",
                resp.status_code,
            )
            return False, False, []

        body: dict[str, Any] = resp.json()
        user_analysis = body.get("userPromptAnalysis")
        user_attack = bool(isinstance(user_analysis, dict) and user_analysis.get("attackDetected"))
        doc_analyses = body.get("documentsAnalysis")
        doc_attack = bool(
            isinstance(doc_analyses, list)
            and any(isinstance(d, dict) and d.get("attackDetected") for d in doc_analyses)
        )
        labels: list[str] = []
        if user_attack:
            labels.append("azure_prompt_shield:user_prompt_attack")
        if doc_attack:
            labels.append("azure_prompt_shield:document_indirect_attack")
        return user_attack, doc_attack, labels
    except Exception as exc:
        logger.warning("Azure Prompt Shields request skipped due to transport error: %s", exc)
        return False, False, []


async def screen_audit_inputs(
    extracted_pdf_text: str,
    *,
    custom_user_input: str = "",
    pdf_hidden_text_alerts: list[str] | None = None,
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> SecurityScreenResult:
    """Screen extracted PDF text and user inputs via Model Armor / Azure Prompt Shields + local shield."""
    cfg = settings or get_settings()

    # 1. Screen explicit custom user input strictly (direct override attempts are BLOCKED)
    if custom_user_input.strip():
        user_check = detect_and_sanitize_injections(
            custom_user_input,
            strict_block_on_override=True,
        )
        if user_check.status == "BLOCKED":
            return user_check

    # 2. Screen statutory PDF text (embedded adversarial payloads in footnotes/white-on-white are SANITIZED)
    local_result = detect_and_sanitize_injections(
        extracted_pdf_text,
        pdf_hidden_text_alerts=pdf_hidden_text_alerts,
        strict_block_on_override=False,
    )

    findings = list(local_result.findings)
    model_armor_checked = False

    if cfg.CLOUD_PROVIDER == "azure":
        should_call_azure_ps = bool(
            cfg.AZURE_CONTENT_SAFETY_ENDPOINT.strip() and cfg.AZURE_CONTENT_SAFETY_KEY.strip()
        ) and (http_client is not None or (not cfg.VERICALL_USE_MEMORY_STORE and not cfg.ADK_EVAL_MODE))
        if should_call_azure_ps:
            user_attack, _, ps_labels = await call_azure_prompt_shields(
                user_prompt=custom_user_input,
                document_text=extracted_pdf_text,
                endpoint=cfg.AZURE_CONTENT_SAFETY_ENDPOINT,
                api_key=cfg.AZURE_CONTENT_SAFETY_KEY,
                http_client=http_client,
            )
            model_armor_checked = True
            for lbl in ps_labels:
                if lbl not in findings:
                    findings.append(lbl)
            if user_attack and custom_user_input.strip():
                return SecurityScreenResult(
                    status="BLOCKED",
                    sanitized_text=local_result.sanitized_text,
                    findings=findings,
                    model_armor_checked=True,
                    blocked_reason=(
                        "Azure AI Content Safety Prompt Shields blocked adversarial prompt injection in user input."
                    ),
                )
    else:
        template_name = cfg.resolved_model_armor_template
        should_call_remote_ma = bool(template_name) and (
            http_client is not None or (not cfg.VERICALL_USE_MEMORY_STORE and not cfg.ADK_EVAL_MODE)
        )

        if should_call_remote_ma:
            combined_probe = (
                f"{custom_user_input}\n{extracted_pdf_text}"
                if custom_user_input.strip()
                else extracted_pdf_text
            )
            ma_matched, ma_labels = await call_model_armor_sanitize_prompt(
                combined_probe,
                template_name=template_name,
                region=cfg.GCP_REGION,
                http_client=http_client,
            )
            model_armor_checked = True
            for lbl in ma_labels:
                if lbl not in findings:
                    findings.append(lbl)
            if ma_matched and custom_user_input.strip():
                # Check if the user input itself caused the match
                user_ma_match, _ = await call_model_armor_sanitize_prompt(
                    custom_user_input,
                    template_name=template_name,
                    region=cfg.GCP_REGION,
                    http_client=http_client,
                )
                if user_ma_match:
                    return SecurityScreenResult(
                        status="BLOCKED",
                        sanitized_text=local_result.sanitized_text,
                        findings=findings,
                        model_armor_checked=True,
                        blocked_reason="Model Armor blocked adversarial prompt injection in user input.",
                    )

    final_status: ModelArmorStatus = "SANITIZED" if findings else "CLEAN"
    return SecurityScreenResult(
        status=final_status,
        sanitized_text=local_result.sanitized_text,
        findings=findings,
        model_armor_checked=model_armor_checked,
    )


# ---------------------------------------------------------------------------
# 3. Google Cloud DLP (Sensitive Data Protection) Diagnostic Log Redaction
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_INDIA_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\d)")
_ACCOUNT_RE = re.compile(
    r"(?:\b(?:acct|account|iban|routing|card)(?:\s*(?:no|num|number|#|:))?\s*[:#-]?\s*[A-Z0-9-]{8,24}\b"
    r"|\b(?:\d{4}[-\s]){3}\d{4}\b)",
    re.IGNORECASE,
)

_DLP_INFO_TYPES = [
    {"name": "EMAIL_ADDRESS"},
    {"name": "PHONE_NUMBER"},
    {"name": "US_SOCIAL_SECURITY_NUMBER"},
    {"name": "INDIA_PAN_INDIVIDUAL"},
    {"name": "CREDIT_CARD_NUMBER"},
    {"name": "FINANCIAL_ACCOUNT_NUMBER"},
    {"name": "IBAN_CODE"},
]


def _regex_redact_pii(text: str) -> str:
    """Fast deterministic local PII/MNPI redaction pass."""
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    redacted = _SSN_RE.sub("[REDACTED_SSN]", redacted)
    redacted = _INDIA_PAN_RE.sub("[REDACTED_PAN]", redacted)
    redacted = _ACCOUNT_RE.sub("[REDACTED_ACCOUNT]", redacted)
    redacted = _PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    return redacted


def redact_sensitive_text(
    text: str,
    *,
    settings: Settings | None = None,
    dlp_client: Any | None = None,
) -> str:
    """Redact PII/MNPI (emails, phones, SSN, PAN, account numbers) using Cloud DLP + regex shield."""
    if not text:
        return text

    cfg = settings or get_settings()
    working = text

    should_call_dlp = dlp_client is not None or (
        cfg.CLOUD_PROVIDER == "gcp"
        and cfg.ENABLE_CLOUD_DLP
        and not cfg.VERICALL_USE_MEMORY_STORE
        and not cfg.ADK_EVAL_MODE
    )

    if should_call_dlp:
        try:
            dlp_v2: Any = importlib.import_module("google.cloud.dlp_v2")

            client = dlp_client or dlp_v2.DlpServiceClient()
            parent = f"projects/{cfg.GCP_PROJECT_ID}/locations/global"
            inspect_config: dict[str, Any] = {
                "info_types": _DLP_INFO_TYPES,
                "min_likelihood": "POSSIBLE",
            }
            deidentify_config: dict[str, Any] = {
                "info_type_transformations": {
                    "transformations": [
                        {"primitive_transformation": {"replace_with_info_type_config": {}}}
                    ]
                }
            }
            response = client.deidentify_content(
                request={
                    "parent": parent,
                    "inspect_config": inspect_config,
                    "deidentify_config": deidentify_config,
                    "item": {"value": working},
                }
            )
            if response and getattr(response, "item", None) and response.item.value:
                working = response.item.value
        except Exception:
            # Fallback to deterministic local redaction so logging never fails or leaks PII
            pass

    return _regex_redact_pii(working)


class DlpRedactingLogFilter(logging.Filter):
    """Python logging.Filter redacting PII/MNPI before log emission."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = _regex_redact_pii(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True
