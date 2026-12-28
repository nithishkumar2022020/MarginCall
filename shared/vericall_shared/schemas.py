"""Canonical Pydantic v2 data contracts shared across Service A, Service B, Evals, and UI."""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    PlainSerializer,
    WithJsonSchema,
    field_validator,
)

# ---------------------------------------------------------------------------
# Canonical Literal Taxonomies
# ---------------------------------------------------------------------------

DatasetKey = Literal["US_10Q", "SEBI_LODR", "IPO_DRHP"]

SeverityLevel = Literal["CRITICAL", "HIGH", "MEDIUM"]

AcousticMarker = Literal[
    "pitch_shift",
    "hesitation_cluster",
    "evasive_pivot",
    "qualifier_stacking",
]

ComparisonBasis = Literal["QoQ", "YoY", "TTM", "Restated_DRHP"]

AccountingStandard = Literal["US-GAAP", "Non-GAAP", "Ind-AS", "IFRS"]

DriftClassification = Literal[
    "GUIDANCE_WALKBACK",
    "REPEATED_ONE_OFF",
    "KPI_DEFINITION_SHIFT",
    "CONSISTENT",
]

DiscrepancyCategory = Literal[
    "MARGIN_BRIDGE_SPIN",
    "WORKING_CAPITAL_STRESS",
    "REPEATED_ONE_OFF_DRIFT",
    "FOOTNOTE_OMISSION",
    "GUIDANCE_WALKBACK",
    "RESTATEMENT_GAP",
]

PipelineStage = Literal[
    "SECURITY_SCREEN",
    "FANOUT_EXTRACTION",
    "EXTRACTION_BARRIER",
    "A2A_MATH_SANDBOX",
    "FORENSIC_SYNTHESIS",
    "CRITIC_AUDIT",
    "SEALED",
]

PipelineStatus = Literal["PENDING", "RUNNING", "COMPLETED", "RETRYING", "FAILED"]

ModelArmorStatus = Literal["CLEAN", "SANITIZED", "BLOCKED"]

# ---------------------------------------------------------------------------
# Precision Decimal Coercion & Clean JSON / Gemini Schema Serialization
# ---------------------------------------------------------------------------

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def _coerce_decimal(value: Any) -> Decimal:
    """Coerce float, int, str, or Decimal into an exact finite Decimal."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Decimal value must be finite")
        return value
    if isinstance(value, bool):
        raise ValueError("Boolean value cannot be coerced to Decimal")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("NaN or Infinite float cannot be coerced to Decimal")
        return Decimal(str(value))
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            raise ValueError("Empty string cannot be coerced to Decimal")
        try:
            parsed = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid Decimal string: {value!r}") from exc
        if not parsed.is_finite():
            raise ValueError("Decimal value must be finite")
        return parsed
    raise TypeError(f"Unsupported type for Decimal coercion: {type(value).__name__}")


def _serialize_decimal_json(value: Decimal) -> str:
    """Serialize Decimal cleanly without scientific notation noise."""
    normalized = format(value, "f")
    if "." in normalized:
        normalized = normalized.rstrip("0").rstrip(".")
    return normalized or "0"


CoercedDecimal = Annotated[
    Decimal,
    BeforeValidator(_coerce_decimal),
    PlainSerializer(_serialize_decimal_json, return_type=str, when_used="json"),
    WithJsonSchema({"type": "number"}, mode="validation"),
    WithJsonSchema({"type": "string"}, mode="serialization"),
]


# ---------------------------------------------------------------------------
# 1. Audio & Paralinguistic Claim Extraction Contracts
# ---------------------------------------------------------------------------


class AudioClaim(BaseModel):
    claim_id: str
    speaker_role: str
    verbatim_quote: str
    timestamp_mm_ss: str
    audio_timestamp_sec: float
    audio_end_sec: float
    vocal_hedging_score: float
    acoustic_markers: list[AcousticMarker]
    metric_target: str
    claimed_value_raw: str
    comparison_basis: ComparisonBasis = "YoY"


class AudioExtractionResult(BaseModel):
    claims: list[AudioClaim]
    overall_hedging_index: float
    call_duration_sec: float


# ---------------------------------------------------------------------------
# 2. Statutory Filing Table & Footnote Extraction Contracts
# ---------------------------------------------------------------------------


class FilingMetric(BaseModel):
    metric_id: str
    metric_name: str
    statement_or_table: str
    page_number: int
    current_period_value: CoercedDecimal
    prior_period_value: CoercedDecimal
    comparison_basis: ComparisonBasis = "YoY"
    unit: str
    accounting_standard: AccountingStandard = "US-GAAP"
    footnote_ref: str | None = None
    footnote_disclosure_risk: str | None = None

    @field_validator("page_number")
    @classmethod
    def _validate_page_number(cls, value: int) -> int:
        if value < 1:
            raise ValueError("page_number must be 1-indexed (>= 1)")
        return value


class FilingExtractionResult(BaseModel):
    company_name: str
    ticker: str
    jurisdiction: DatasetKey
    fiscal_period: str
    metrics: list[FilingMetric]


# ---------------------------------------------------------------------------
# 3. BigQuery Multi-Quarter Narrative Drift Contracts
# ---------------------------------------------------------------------------


class HistoricalClaimMatch(BaseModel):
    prior_period: str
    speaker_or_section: str
    prior_quote: str
    prior_reported_value: float | None = None
    unit: str | None = None
    cosine_similarity: float
    drift_classification: DriftClassification


class HistoricalDriftResult(BaseModel):
    matches: list[HistoricalClaimMatch]
    narrative_drift_summary: str


# ---------------------------------------------------------------------------
# 4. Zero-Trust A2A Sandbox Math Verification Contracts
# ---------------------------------------------------------------------------


class MathVerificationPairInput(BaseModel):
    pair_id: str
    claim_id: str
    metric_id: str
    metric_name: str
    executive_claim_text: str
    claimed_numeric: CoercedDecimal | None = None
    current_period_value: CoercedDecimal
    prior_period_value: CoercedDecimal
    unit: str
    accounting_standard: str = "US-GAAP"
    ancillary_inputs: dict[str, CoercedDecimal] = Field(default_factory=dict)


class MathVerificationBatchInput(BaseModel):
    audit_id: str
    pairs: list[MathVerificationPairInput]


class VerifiedMath(BaseModel):
    pair_id: str
    claim_id: str
    metric_id: str
    metric_name: str
    computed_pct_delta: CoercedDecimal
    computed_bps_delta: int
    forensic_ratios: dict[str, str] = Field(default_factory=dict)
    discrepancy_detected: bool
    materiality_summary: str
    python_code_executed: str
    sandbox_stdout: str
    sha256_proof_hash: str = Field(
        description="64-character lowercase hexadecimal SHA-256 proof digest"
    )

    @field_validator("sha256_proof_hash")
    @classmethod
    def _validate_sha256_hex(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not _SHA256_HEX_RE.match(normalized):
            raise ValueError(
                "sha256_proof_hash must be a valid 64-character hexadecimal SHA-256 string"
            )
        return normalized


class VerifiedMathBatch(BaseModel):
    results: list[VerifiedMath]
    verifier_service_identity: str = "vericall-math-verifier"


# ---------------------------------------------------------------------------
# 5. Bounded Compliance Critic Contracts
# ---------------------------------------------------------------------------


class CriticCardCheck(BaseModel):
    card_id: str
    quote_verified: bool
    page_verified: bool
    unit_parity_verified: bool
    math_hash_verified: bool
    materiality_threshold_met: bool
    rejection_reason: str | None = None


class CriticAuditVerdict(BaseModel):
    approved: bool
    iteration: int
    checks: list[CriticCardCheck]
    rejected_card_ids: list[str] = Field(default_factory=list)
    refinement_directives: str = ""


# ---------------------------------------------------------------------------
# 6. Pipeline Telemetry, Discrepancy Cards & Sealed AuditReport Contracts
# ---------------------------------------------------------------------------


class PipelineStageEvent(BaseModel):
    stage: Literal[
        "SECURITY_SCREEN",
        "FANOUT_EXTRACTION",
        "EXTRACTION_BARRIER",
        "A2A_MATH_SANDBOX",
        "FORENSIC_SYNTHESIS",
        "CRITIC_AUDIT",
        "SEALED",
    ]
    status: Literal["PENDING", "RUNNING", "COMPLETED", "RETRYING", "FAILED"]
    detail: str
    timestamp_iso: str
    critic_pass: int = 0


class DiscrepancyCard(BaseModel):
    card_id: str
    severity: SeverityLevel
    category: DiscrepancyCategory
    headline: str
    metric_name: str
    audio_claim: AudioClaim
    filing_reality: FilingMetric
    verified_math: VerifiedMath
    historical_drift: list[HistoricalClaimMatch] = Field(default_factory=list)
    forensic_analysis: str


class AuditReport(BaseModel):
    audit_id: str
    owner_uid: str = "PUBLIC_SHOWCASE"
    is_showcase: bool = False
    dataset_key: DatasetKey
    company_name: str
    ticker: str
    fiscal_period: str
    executive_credibility_index: int
    executive_summary: str
    audio_url: str
    pdf_url: str
    discrepancy_cards: list[DiscrepancyCard]
    all_audio_claims: list[AudioClaim] = Field(default_factory=list)
    pipeline_events: list[PipelineStageEvent] = Field(default_factory=list)
    critic_passes_completed: int = 1
    model_armor_status: Literal["CLEAN", "SANITIZED", "BLOCKED"] = "CLEAN"
    cloud_trace_id: str = ""
    cloud_trace_url: str = ""
    feedback_counts: dict[str, int] = Field(default_factory=dict)
    created_at_iso: str

    @field_validator("executive_credibility_index")
    @classmethod
    def _validate_credibility_index(cls, value: int) -> int:
        if not 0 <= value <= 100:
            raise ValueError("executive_credibility_index must be between 0 and 100")
        return value
