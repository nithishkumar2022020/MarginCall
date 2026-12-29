"""Real-time SEC EDGAR XBRL / 10-Q / 10-K regulatory feed & deterministic statutory PDF builder."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
import os
from pathlib import Path
import re
import time
from typing import Any

import httpx

from vericall_shared.schemas import DatasetKey

SEC_FAIR_ACCESS_USER_AGENT = "MarginCall Institutional Forensics compliance@margincall.org"
SEC_SUBMISSIONS_URL_TMPL = "https://data.sec.gov/submissions/CIK{cik10}.json"
SEC_COMPANY_FACTS_URL_TMPL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json"
SEC_TICKERS_DIRECTORY_URL = "https://www.sec.gov/files/company_tickers.json"
FEED_CACHE_TTL_SECONDS = 900.0  # 15-minute TTL

_TICKER_RE = re.compile(r"^[A-Za-z0-9.\-]{1,12}$")
_PERIODIC_FORMS = frozenset({"10-Q", "10-K", "20-F", "6-K", "10-Q/A", "10-K/A", "20-F/A"})

# Built-in instant CIK directory for major US & ADR issuers (zero-padded 10-digit CIKs)
BUILTIN_SEC_ISSUER_METADATA: dict[str, tuple[str, str]] = {
    "HPQ": ("0000047217", "HP Inc."),
    "NVDA": ("0001045810", "NVIDIA Corporation"),
    "AAPL": ("0000320193", "Apple Inc."),
    "MSFT": ("0000789019", "Microsoft Corporation"),
    "GOOGL": ("0001652044", "Alphabet Inc."),
    "AMZN": ("0001018724", "Amazon.com, Inc."),
    "META": ("0001326801", "Meta Platforms, Inc."),
    "TSLA": ("0001318605", "Tesla, Inc."),
    "AMD": ("0000002488", "Advanced Micro Devices, Inc."),
    "INTC": ("0000050863", "Intel Corporation"),
    "LSCC": ("0000855658", "Lattice Semiconductor Corp."),
    "ORCL": ("0001341439", "Oracle Corporation"),
    "CRM": ("0001108524", "Salesforce, Inc."),
    "NFLX": ("0001065280", "Netflix, Inc."),
    "JPM": ("0000019617", "JPMorgan Chase & Co."),
    "INFY": ("0001067491", "Infosys Limited"),
}

BUILTIN_SEC_CIK_DIRECTORY: dict[str, str] = {
    sym: meta[0] for sym, meta in BUILTIN_SEC_ISSUER_METADATA.items()
}

_DEFAULT_FEATURED_SEC_TICKERS: tuple[str, ...] = (
    "NVDA",
    "AAPL",
    "MSFT",
    "GOOGL",
    "AMZN",
    "META",
    "TSLA",
    "AMD",
    "JPM",
    "INTC",
    "ORCL",
    "CRM",
    "NFLX",
)


@dataclass(frozen=True)
class VerifiedRegistryBundleSpec:
    """Verified multi-jurisdiction statutory PDF + call recording bundle descriptor."""

    slug: str
    dataset_key: DatasetKey
    ticker: str
    company_name: str
    identifier: str
    jurisdiction_label: str
    fiscal_period: str
    pdf_rel_path: str
    pdf_filename: str
    audio_rel_path: str
    audio_filename: str
    external_filing_url: str


VERIFIED_REGISTRY_BUNDLES: tuple[VerifiedRegistryBundleSpec, ...] = (
    VerifiedRegistryBundleSpec(
        slug="hpq",
        dataset_key="US_10Q",
        ticker="HPQ",
        company_name="HP Inc.",
        identifier="CIK 0000047217",
        jurisdiction_label="SEC Form 10-Q · US-GAAP",
        fiscal_period="Q3 FY26",
        pdf_rel_path="showcase_media/showcase_us_10q/filing.pdf",
        pdf_filename="HPQ_Q3_FY26_Form_10Q.pdf",
        audio_rel_path="showcase_media/showcase_us_10q/audio.mp3",
        audio_filename="HPQ_Q3_FY26_Earnings_Call.mp3",
        external_filing_url="https://www.sec.gov/edgar/browse/?CIK=0000047217",
    ),
    VerifiedRegistryBundleSpec(
        slug="infy",
        dataset_key="SEBI_LODR",
        ticker="INFY",
        company_name="Infosys Limited",
        identifier="CIN L85110KA1981PLC013115",
        jurisdiction_label="NSE/BSE Reg 33 · Ind-AS",
        fiscal_period="Q3 FY26",
        pdf_rel_path="showcase_media/showcase_sebi_lodr/filing.pdf",
        pdf_filename="INFY_Q3_FY26_SEBI_LODR_Reg33.pdf",
        audio_rel_path="showcase_media/showcase_sebi_lodr/audio.mp3",
        audio_filename="INFY_Q3_FY26_Earnings_Call.mp3",
        external_filing_url="https://www.nseindia.com/companies-listing/corporate-filings-financial-results",
    ),
    VerifiedRegistryBundleSpec(
        slug="fractal",
        dataset_key="IPO_DRHP",
        ticker="FRACTAL",
        company_name="Fractal Analytics Limited",
        identifier="CIN U72900MH2000PLC125369",
        jurisdiction_label="SEBI ICDR DRHP · Restated Ind-AS",
        fiscal_period="FY26 DRHP",
        pdf_rel_path="showcase_media/showcase_ipo_drhp/filing.pdf",
        pdf_filename="FRACTAL_FY26_SEBI_IPO_DRHP.pdf",
        audio_rel_path="showcase_media/showcase_ipo_drhp/audio.mp3",
        audio_filename="FRACTAL_FY26_Roadshow_Briefing.mp3",
        external_filing_url="https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
    ),
    VerifiedRegistryBundleSpec(
        slug="lscc",
        dataset_key="US_10Q",
        ticker="LSCC",
        company_name="Lattice Semiconductor Corp.",
        identifier="CIK 0000855658",
        jurisdiction_label="SEC Form 10-Q · US-GAAP",
        fiscal_period="Q3 FY25",
        pdf_rel_path="us_10q_sample/filing.pdf",
        pdf_filename="LSCC_Q3_FY25_Form_10Q.pdf",
        audio_rel_path="us_10q_sample/audio.wav",
        audio_filename="LSCC_Q3_FY25_Earnings_Call.wav",
        external_filing_url="https://www.sec.gov/edgar/browse/?CIK=0000855658",
    ),
    VerifiedRegistryBundleSpec(
        slug="dixon",
        dataset_key="SEBI_LODR",
        ticker="DIXON",
        company_name="Dixon Technologies (India) Ltd.",
        identifier="CIN L32101UP1993PLC066581",
        jurisdiction_label="NSE/BSE Reg 33 · Ind-AS",
        fiscal_period="Q3 FY26",
        pdf_rel_path="india_sebi_sample/filing.pdf",
        pdf_filename="DIXON_Q3_FY26_SEBI_LODR_Reg33.pdf",
        audio_rel_path="india_sebi_sample/audio.wav",
        audio_filename="DIXON_Q3_FY26_Earnings_Call.wav",
        external_filing_url="https://www.nseindia.com/companies-listing/corporate-filings-financial-results",
    ),
    VerifiedRegistryBundleSpec(
        slug="ather",
        dataset_key="IPO_DRHP",
        ticker="ATHER",
        company_name="Ather Energy Limited",
        identifier="CIN U40100KA2013PLC093769",
        jurisdiction_label="SEBI ICDR DRHP · Restated Ind-AS",
        fiscal_period="FY25 DRHP",
        pdf_rel_path="ipo_drhp_sample/filing.pdf",
        pdf_filename="ATHER_FY25_SEBI_IPO_DRHP.pdf",
        audio_rel_path="ipo_drhp_sample/audio.wav",
        audio_filename="ATHER_FY25_Roadshow_Briefing.wav",
        external_filing_url="https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
    ),
)

_REGISTRY_BUNDLES_BY_SLUG: dict[str, VerifiedRegistryBundleSpec] = {
    b.slug: b for b in VERIFIED_REGISTRY_BUNDLES
}

_XBRL_METRIC_SPECS: tuple[tuple[str, str, tuple[str, ...], bool], ...] = (
    (
        "revenue",
        "Revenue",
        (
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "Revenue",
        ),
        True,
    ),
    (
        "gross_profit",
        "Gross Profit",
        ("GrossProfit",),
        True,
    ),
    (
        "operating_income",
        "Operating Income (Loss)",
        (
            "OperatingIncomeLoss",
            "ProfitLossFromOperatingActivities",
        ),
        True,
    ),
    (
        "net_income",
        "Net Income (Loss)",
        (
            "NetIncomeLoss",
            "ProfitLoss",
        ),
        True,
    ),
    (
        "inventory_net",
        "Inventories, Net",
        (
            "InventoryNet",
            "Inventories",
        ),
        False,
    ),
    (
        "operating_cash_flow",
        "Net Cash Provided by (Used in) Operating Activities",
        (
            "NetCashProvidedByUsedInOperatingActivities",
            "CashFlowsFromUsedInOperatingActivities",
        ),
        True,
    ),
)

_FEED_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_TICKER_MAP_CACHE: tuple[float, dict[str, str]] | None = None
_SEC_DIRECTORY_ENTRIES_CACHE: tuple[float, list[tuple[str, str, str]]] | None = None


class InvalidSecTickerError(ValueError):
    """Raised when a caller supplies an empty or syntactically invalid SEC ticker."""


class InvalidFeedItemIdError(ValueError):
    """Raised when a filing download item_id is missing or malformed."""


class FeedItemNotFoundError(LookupError):
    """Raised when a requested registry bundle or audio file does not exist."""


class SecTickerNotFoundError(LookupError):
    """Raised when a ticker cannot be resolved to a valid SEC EDGAR CIK."""


class SecUpstreamUnavailableError(RuntimeError):
    """Raised when SEC EDGAR upstream endpoints time out or return 5xx/429."""


def clear_sec_feed_cache() -> None:
    """Clear in-memory SEC EDGAR feed and ticker caches (used in isolated unit tests)."""
    global _TICKER_MAP_CACHE, _SEC_DIRECTORY_ENTRIES_CACHE
    _FEED_CACHE.clear()
    _TICKER_MAP_CACHE = None
    _SEC_DIRECTORY_ENTRIES_CACHE = None


def validate_and_normalize_ticker(ticker: str) -> str:
    """Validate ticker against `^[A-Za-z0-9.\\-]{1,12}$` and return uppercase symbol."""
    cleaned = (ticker or "").strip().upper()
    if not cleaned or not _TICKER_RE.fullmatch(cleaned):
        raise InvalidSecTickerError(
            f"Invalid ticker symbol {ticker!r}. Expected 1-12 alphanumeric/dot/hyphen characters."
        )
    return cleaned


def _sec_headers() -> dict[str, str]:
    return {
        "User-Agent": SEC_FAIR_ACCESS_USER_AGENT,
        "Accept": "application/json",
    }


def _to_exact_decimal(raw_val: Any) -> Decimal | None:
    if raw_val is None or isinstance(raw_val, bool):
        return None
    if isinstance(raw_val, Decimal):
        return raw_val if raw_val.is_finite() else None
    if isinstance(raw_val, int):
        return Decimal(raw_val)
    try:
        parsed = Decimal(str(raw_val).strip().replace(",", ""))
        return parsed if parsed.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _format_decimal_plain(val: Decimal) -> str:
    rendered = format(val, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    if rendered in ("", "-0"):
        return "0"
    return rendered


def _format_decimal_2dp(val: Decimal) -> str:
    quantized = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if quantized == Decimal(0):
        quantized = Decimal("0.00")
    return format(quantized, "f")


def _duration_bucket(start_iso: str | None, end_iso: str | None) -> str:
    if not start_iso or not end_iso:
        return "instant"
    try:
        days = (date.fromisoformat(end_iso) - date.fromisoformat(start_iso)).days
    except ValueError:
        return "flow_other"
    if 65 <= days <= 115:
        return "quarterly"
    if 160 <= days <= 205:
        return "semiannual"
    if 250 <= days <= 295:
        return "nine_month"
    if 330 <= days <= 385:
        return "annual"
    return "flow_other"


def _safe_iso_to_date(iso_str: str) -> date | None:
    try:
        return date.fromisoformat(iso_str)
    except ValueError:
        return None


def _build_pair_from_bucket_entries(
    *,
    concept: str,
    taxonomy: str,
    unit: str,
    chosen_bucket: str,
    bucket_items: list[dict[str, Any]],
    target_curr_end: str | None = None,
    target_prior_end: str | None = None,
) -> dict[str, Any] | None:
    dedup_by_end: dict[str, dict[str, Any]] = {}
    for entry in bucket_items:
        end_key = entry["end"]
        prev = dedup_by_end.get(end_key)
        if prev is None or entry["filed"] >= prev["filed"]:
            dedup_by_end[end_key] = entry

    ordered = sorted(dedup_by_end.values(), key=lambda x: x["end"])
    if not ordered:
        return None

    if target_curr_end is not None:
        current_rec = dedup_by_end.get(target_curr_end)
        if current_rec is None:
            return None
        if target_prior_end is not None and target_prior_end in dedup_by_end:
            prior_rec = dedup_by_end[target_prior_end]
        else:
            earlier = [r for r in ordered if r["end"] < target_curr_end]
            prior_rec = earlier[-1] if earlier else current_rec
    else:
        current_rec = ordered[-1]
        prior_rec = ordered[-2] if len(ordered) >= 2 else ordered[-1]

        # Prefer exact YoY same-quarter match (~1 year prior) when available
        curr_dt = _safe_iso_to_date(current_rec["end"])
        if len(ordered) >= 3 and current_rec["fp"] in {"Q1", "Q2", "Q3", "Q4"}:
            same_fp_priors = [
                r for r in ordered[:-1] if r["fp"] == current_rec["fp"] and r["end"] < current_rec["end"]
            ]
            if same_fp_priors:
                cand_prior = same_fp_priors[-1]
                prior_dt = _safe_iso_to_date(cand_prior["end"])
                if curr_dt is None or prior_dt is None or 300 <= (curr_dt - prior_dt).days <= 430:
                    prior_rec = cand_prior

    curr_val: Decimal = current_rec["val"]
    prior_val: Decimal = prior_rec["val"]
    if prior_val != Decimal(0):
        delta_pct = (((curr_val - prior_val) / abs(prior_val)) * Decimal(100)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        delta_pct = Decimal("0.00")

    delta_bps = int((delta_pct * Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    curr_dt_obj = _safe_iso_to_date(current_rec["end"])
    end_ordinal = curr_dt_obj.toordinal() if curr_dt_obj is not None else 0

    return {
        "concept": concept,
        "taxonomy": taxonomy,
        "unit": unit,
        "period_type": chosen_bucket,
        "current_decimal": curr_val,
        "prior_decimal": prior_val,
        "current_value": _format_decimal_plain(curr_val),
        "prior_value": _format_decimal_plain(prior_val),
        "current_period_start": current_rec["start"],
        "prior_period_start": prior_rec["start"],
        "current_period_end": current_rec["end"],
        "prior_period_end": prior_rec["end"],
        "delta_pct": _format_decimal_2dp(delta_pct),
        "delta_bps": delta_bps,
        "_has_pair": len(ordered) >= 2 and prior_rec["end"] != current_rec["end"],
        "_end_ordinal": end_ordinal,
    }


def _extract_comparable_fact_pair(
    facts_root: dict[str, Any],
    concept_candidates: tuple[str, ...],
    is_duration_flow: bool,
    *,
    anchor_period: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    taxonomies = ("us-gaap", "ifrs-full")
    bucket_rank_map = {
        "quarterly": 0,
        "annual": 1,
        "nine_month": 2,
        "semiannual": 3,
        "flow_other": 4,
        "instant": 0,
    }

    collected_buckets: list[tuple[int, str, str, str, str, list[dict[str, Any]]]] = []
    concept_rank = 0
    for taxonomy in taxonomies:
        tax_dict = facts_root.get(taxonomy)
        if not isinstance(tax_dict, dict):
            continue
        for concept in concept_candidates:
            concept_rank += 1
            concept_obj = tax_dict.get(concept)
            if not isinstance(concept_obj, dict):
                continue
            units_obj = concept_obj.get("units")
            if not isinstance(units_obj, dict) or not units_obj:
                continue

            preferred_unit = (
                "USD"
                if "USD" in units_obj
                else ("shares" if "shares" in units_obj else next(iter(units_obj.keys())))
            )
            raw_entries = units_obj.get(preferred_unit)
            if not isinstance(raw_entries, list) or not raw_entries:
                continue

            valid_entries: list[dict[str, Any]] = []
            for item in raw_entries:
                if not isinstance(item, dict):
                    continue
                form = str(item.get("form") or "").strip().upper()
                if form and form not in _PERIODIC_FORMS:
                    continue
                dec_val = _to_exact_decimal(item.get("val"))
                end_dt = str(item.get("end") or "").strip()
                if dec_val is None or not end_dt:
                    continue
                start_dt = str(item.get("start") or "").strip() or None
                bucket = _duration_bucket(start_dt, end_dt) if is_duration_flow else "instant"
                valid_entries.append(
                    {
                        "val": dec_val,
                        "start": start_dt,
                        "end": end_dt,
                        "filed": str(item.get("filed") or ""),
                        "form": form,
                        "fp": str(item.get("fp") or ""),
                        "bucket": bucket,
                    }
                )

            if not valid_entries:
                continue

            by_bucket: dict[str, list[dict[str, Any]]] = {}
            for entry in valid_entries:
                by_bucket.setdefault(entry["bucket"], []).append(entry)

            for b_name, b_items in by_bucket.items():
                collected_buckets.append(
                    (concept_rank, taxonomy, concept, preferred_unit, b_name, b_items)
                )

    if not collected_buckets:
        return None

    # 1. If anchored to revenue's exact duration bucket & period end, lock to that exact period first!
    if anchor_period is not None and is_duration_flow:
        target_bucket = str(anchor_period.get("period_type") or "")
        target_curr_end = str(anchor_period.get("current_period_end") or "")
        target_prior_end = str(anchor_period.get("prior_period_end") or "")
        if target_bucket and target_curr_end:
            for _, taxonomy, concept, pref_unit, b_name, b_items in collected_buckets:
                if b_name != target_bucket:
                    continue
                aligned = _build_pair_from_bucket_entries(
                    concept=concept,
                    taxonomy=taxonomy,
                    unit=pref_unit,
                    chosen_bucket=b_name,
                    bucket_items=b_items,
                    target_curr_end=target_curr_end,
                    target_prior_end=target_prior_end or None,
                )
                if aligned is not None:
                    return aligned

    # 2. Build candidate pairs across all concepts & buckets, discarding stale deprecated XBRL tags
    candidates: list[tuple[int, dict[str, Any]]] = []
    for c_rank, taxonomy, concept, pref_unit, b_name, b_items in collected_buckets:
        pair = _build_pair_from_bucket_entries(
            concept=concept,
            taxonomy=taxonomy,
            unit=pref_unit,
            chosen_bucket=b_name,
            bucket_items=b_items,
        )
        if pair is not None:
            candidates.append((c_rank, pair))

    if not candidates:
        return None

    max_end_ordinal = max(p["_end_ordinal"] for _, p in candidates)
    if max_end_ordinal > 0:
        fresh_candidates = [
            (c_rank, p)
            for c_rank, p in candidates
            if p["_end_ordinal"] > 0 and (max_end_ordinal - p["_end_ordinal"]) <= 220
        ]
        if fresh_candidates:
            candidates = fresh_candidates

    candidates.sort(
        key=lambda item: (
            0 if item[1]["_has_pair"] else 1,
            bucket_rank_map.get(item[1]["period_type"], 9),
            -item[1]["_end_ordinal"],
            item[0],
        )
    )
    return candidates[0][1]


def _compute_derived_margin_metric(
    *,
    concept_name: str,
    label: str,
    numerator_metric: dict[str, Any] | None,
    revenue_metric: dict[str, Any] | None,
    min_valid_pct: Decimal = Decimal("-200"),
    max_valid_pct: Decimal = Decimal("100"),
) -> dict[str, Any] | None:
    if numerator_metric is None or revenue_metric is None:
        return None
    if numerator_metric.get("period_type") != revenue_metric.get("period_type"):
        return None
    if numerator_metric.get("current_period_end") != revenue_metric.get("current_period_end"):
        return None
    if numerator_metric.get("prior_period_end") != revenue_metric.get("prior_period_end"):
        return None

    rev_curr: Decimal = revenue_metric["current_decimal"]
    rev_prior: Decimal = revenue_metric["prior_decimal"]
    num_curr: Decimal = numerator_metric["current_decimal"]
    num_prior: Decimal = numerator_metric["prior_decimal"]
    if rev_curr <= Decimal(0) or rev_prior <= Decimal(0):
        return None

    curr_margin = ((num_curr / rev_curr) * Decimal(100)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )
    prior_margin = ((num_prior / rev_prior) * Decimal(100)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )
    if not (min_valid_pct <= curr_margin <= max_valid_pct):
        return None
    if not (min_valid_pct <= prior_margin <= max_valid_pct):
        return None

    delta_bps = int(
        ((curr_margin - prior_margin) * Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    )
    if prior_margin != Decimal(0):
        delta_pct = (((curr_margin - prior_margin) / abs(prior_margin)) * Decimal(100)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        delta_pct = Decimal("0.00")

    return {
        "concept": concept_name,
        "label": label,
        "unit": "PCT",
        "current_value": _format_decimal_2dp(curr_margin),
        "prior_value": _format_decimal_2dp(prior_margin),
        "current_period_end": revenue_metric["current_period_end"],
        "prior_period_end": revenue_metric["prior_period_end"],
        "delta_pct": _format_decimal_2dp(delta_pct),
        "delta_bps": delta_bps,
    }


async def _fetch_sec_json(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    try:
        resp = await client.get(url, headers=_sec_headers(), timeout=20.0)
    except httpx.HTTPError as exc:
        raise SecUpstreamUnavailableError(
            f"SEC EDGAR upstream connection failed ({url}): {type(exc).__name__}"
        ) from exc

    if resp.status_code == 404:
        raise SecTickerNotFoundError(f"SEC EDGAR resource not found: {url}")
    if resp.status_code in (403, 429) or resp.status_code >= 500:
        raise SecUpstreamUnavailableError(
            f"SEC EDGAR upstream returned HTTP {resp.status_code} for {url}"
        )
    if resp.status_code >= 400:
        raise SecUpstreamUnavailableError(f"Unexpected SEC EDGAR HTTP {resp.status_code} for {url}")

    try:
        parsed = resp.json()
    except Exception as exc:
        raise SecUpstreamUnavailableError(f"Invalid JSON from SEC EDGAR ({url})") from exc
    if not isinstance(parsed, dict):
        raise SecUpstreamUnavailableError(f"Unexpected non-object payload from SEC EDGAR ({url})")
    return parsed


async def resolve_sec_cik10(ticker: str, *, client: httpx.AsyncClient) -> str:
    """Resolve uppercase ticker to zero-padded 10-digit SEC CIK."""
    global _TICKER_MAP_CACHE
    norm = validate_and_normalize_ticker(ticker)
    if norm in BUILTIN_SEC_CIK_DIRECTORY:
        return BUILTIN_SEC_CIK_DIRECTORY[norm]

    alt_hyphen = norm.replace(".", "-")
    if alt_hyphen in BUILTIN_SEC_CIK_DIRECTORY:
        return BUILTIN_SEC_CIK_DIRECTORY[alt_hyphen]

    now = time.monotonic()
    ticker_map: dict[str, str] | None = None
    if _TICKER_MAP_CACHE is not None and (now - _TICKER_MAP_CACHE[0]) < FEED_CACHE_TTL_SECONDS:
        ticker_map = _TICKER_MAP_CACHE[1]

    if ticker_map is None:
        raw_dir = await _fetch_sec_json(client, SEC_TICKERS_DIRECTORY_URL)
        built_map: dict[str, str] = {}
        for entry in raw_dir.values():
            if isinstance(entry, dict) and entry.get("ticker") and entry.get("cik_str") is not None:
                sym = str(entry["ticker"]).strip().upper()
                try:
                    built_map[sym] = f"{int(entry['cik_str']):010d}"
                except (TypeError, ValueError):
                    continue
        ticker_map = built_map
        _TICKER_MAP_CACHE = (now, ticker_map)

    resolved = ticker_map.get(norm) or ticker_map.get(alt_hyphen)
    if not resolved:
        raise SecTickerNotFoundError(f"Ticker '{norm}' was not found in the SEC EDGAR CIK registry.")
    return resolved


def _extract_latest_periodic_filing(
    cik10: str,
    submissions: dict[str, Any],
) -> dict[str, str]:
    filings_recent = (submissions.get("filings") or {}).get("recent") or {}
    forms = filings_recent.get("form") or []
    filing_dates = filings_recent.get("filingDate") or []
    report_dates = filings_recent.get("reportDate") or []
    accession_numbers = filings_recent.get("accessionNumber") or []
    primary_docs = filings_recent.get("primaryDocument") or []

    target_forms = ("10-Q", "10-K", "20-F", "6-K")
    count = min(len(forms), len(accession_numbers))
    chosen_idx: int | None = None
    for idx in range(count):
        if str(forms[idx]).strip().upper() in target_forms:
            chosen_idx = idx
            break
    if chosen_idx is None and count > 0:
        chosen_idx = 0

    if chosen_idx is None:
        return {
            "form": "10-Q",
            "filing_date": "",
            "report_date": "",
            "accession_number": "",
            "primary_document": "",
            "sec_filing_url": f"https://www.sec.gov/edgar/browse/?CIK={cik10}",
        }

    form_val = str(forms[chosen_idx]).strip()
    f_date = str(filing_dates[chosen_idx]).strip() if chosen_idx < len(filing_dates) else ""
    r_date = str(report_dates[chosen_idx]).strip() if chosen_idx < len(report_dates) else ""
    acc_no = str(accession_numbers[chosen_idx]).strip()
    prim_doc = str(primary_docs[chosen_idx]).strip() if chosen_idx < len(primary_docs) else ""

    acc_nodash = acc_no.replace("-", "")
    cik_int = int(cik10)
    if acc_nodash and prim_doc:
        sec_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{prim_doc}"
    else:
        sec_url = f"https://www.sec.gov/edgar/browse/?CIK={cik10}"

    return {
        "form": form_val,
        "filing_date": f_date,
        "report_date": r_date,
        "accession_number": acc_no,
        "primary_document": prim_doc,
        "sec_filing_url": sec_url,
    }


async def fetch_sec_edgar_company_feed(
    ticker: str,
    *,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch live SEC EDGAR submission metadata & exact Decimal XBRL GAAP metrics for ``ticker``."""
    norm_ticker = validate_and_normalize_ticker(ticker)
    use_cache = client is None and transport is None
    now_mono = time.monotonic()

    if use_cache and norm_ticker in _FEED_CACHE:
        cached_ts, cached_payload = _FEED_CACHE[norm_ticker]
        if (now_mono - cached_ts) < FEED_CACHE_TTL_SECONDS:
            return dict(cached_payload)

    owns_client = client is None
    active_client = client or httpx.AsyncClient(transport=transport, follow_redirects=True)
    try:
        cik10 = await resolve_sec_cik10(norm_ticker, client=active_client)
        submissions_url = SEC_SUBMISSIONS_URL_TMPL.format(cik10=cik10)
        facts_url = SEC_COMPANY_FACTS_URL_TMPL.format(cik10=cik10)

        submissions, company_facts = await asyncio.gather(
            _fetch_sec_json(active_client, submissions_url),
            _fetch_sec_json(active_client, facts_url),
        )
    finally:
        if owns_client:
            await active_client.aclose()

    company_name = str(submissions.get("name") or company_facts.get("entityName") or norm_ticker).strip()
    latest_filing = _extract_latest_periodic_filing(cik10, submissions)
    facts_root = company_facts.get("facts")
    facts_dict = facts_root if isinstance(facts_root, dict) else {}

    raw_extracted: dict[str, dict[str, Any]] = {}
    public_metrics: dict[str, dict[str, Any]] = {}

    income_statement_aligned_keys = {"gross_profit", "operating_income", "net_income"}
    for key, label, concepts, is_flow in _XBRL_METRIC_SPECS:
        anchor = raw_extracted.get("revenue") if key in income_statement_aligned_keys else None
        extracted = _extract_comparable_fact_pair(
            facts_dict,
            concepts,
            is_flow,
            anchor_period=anchor,
        )
        if extracted is not None:
            raw_extracted[key] = extracted
            public_metrics[key] = {
                "concept": extracted["concept"],
                "taxonomy": extracted["taxonomy"],
                "label": label,
                "unit": extracted["unit"],
                "period_type": extracted["period_type"],
                "current_value": extracted["current_value"],
                "prior_value": extracted["prior_value"],
                "current_period_end": extracted["current_period_end"],
                "prior_period_end": extracted["prior_period_end"],
                "delta_pct": extracted["delta_pct"],
                "delta_bps": extracted["delta_bps"],
            }

    rev_raw = raw_extracted.get("revenue")
    gp_margin = _compute_derived_margin_metric(
        concept_name="Derived_US_GAAP_GrossMarginPct",
        label="US-GAAP Gross Margin %",
        numerator_metric=raw_extracted.get("gross_profit"),
        revenue_metric=rev_raw,
        min_valid_pct=Decimal("0.01"),
        max_valid_pct=Decimal("100.00"),
    )
    if gp_margin is not None:
        public_metrics["gross_margin_pct"] = gp_margin

    op_margin = _compute_derived_margin_metric(
        concept_name="Derived_US_GAAP_OperatingMarginPct",
        label="US-GAAP Operating Margin %",
        numerator_metric=raw_extracted.get("operating_income"),
        revenue_metric=rev_raw,
    )
    if op_margin is not None:
        public_metrics["operating_margin_pct"] = op_margin

    period_anchor = latest_filing["report_date"] or latest_filing["filing_date"]
    fiscal_period = (
        f"{latest_filing['form']} ({period_anchor})" if period_anchor else latest_filing["form"]
    )

    payload: dict[str, Any] = {
        "source": "SEC_EDGAR_XBRL",
        "ticker": norm_ticker,
        "cik": cik10,
        "company_name": company_name,
        "fiscal_period": fiscal_period,
        "form": latest_filing["form"],
        "filing_date": latest_filing["filing_date"],
        "report_date": latest_filing["report_date"],
        "accession_number": latest_filing["accession_number"],
        "primary_document": latest_filing["primary_document"],
        "sec_filing_url": latest_filing["sec_filing_url"],
        "latest_filing": latest_filing,
        "xbrl_metrics": public_metrics,
        "fetched_at_iso": datetime.now(timezone.utc).isoformat(),
    }

    if use_cache:
        _FEED_CACHE[norm_ticker] = (now_mono, dict(payload))
    return payload


def fetch_sec_edgar_company_feed_sync(
    ticker: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Synchronous convenience wrapper around ``fetch_sec_edgar_company_feed``."""
    return asyncio.run(fetch_sec_edgar_company_feed(ticker, transport=transport))


# ---------------------------------------------------------------------------
# Pure-Stdlib Deterministic %PDF-1.4 Statutory Filing Builder
# ---------------------------------------------------------------------------


def _pdf_escape_ascii(text: str) -> str:
    clean = text.encode("ascii", errors="replace").decode("ascii")
    return clean.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _render_pdf_page_stream(
    *,
    running_header: str,
    section_title: str,
    body_lines: list[str],
    page_num: int,
    total_pages: int,
) -> bytes:
    ops: list[str] = [
        "BT",
        "0.12 0.14 0.18 rg",
        "/F2 9 Tf",
        f"42 756 Td ({_pdf_escape_ascii(f'{running_header}  |  Page {page_num} of {total_pages}')}) Tj",
        "ET",
        "0.72 0.72 0.72 RG 0.6 w 42 748 m 570 748 l S",
        "BT",
        "0.06 0.08 0.12 rg",
        "/F2 11 Tf",
        f"42 728 Td ({_pdf_escape_ascii(section_title)}) Tj",
        "ET",
    ]
    y = 706
    for line in body_lines:
        if y < 52:
            break
        ops.extend(
            [
                "BT",
                "0.08 0.08 0.08 rg",
                "/F3 8.5 Tf",
                f"42 {y} Td ({_pdf_escape_ascii(line)}) Tj",
                "ET",
            ]
        )
        y -= 14

    footer = f"SEC EDGAR Authoritative XBRL Statutory Extract  |  Page {page_num}"
    ops.extend(
        [
            "0.78 0.78 0.78 RG 0.5 w 42 38 m 570 38 l S",
            "BT",
            "0.30 0.30 0.30 rg",
            "/F1 8 Tf",
            f"42 26 Td ({_pdf_escape_ascii(footer)}) Tj",
            "ET",
        ]
    )
    return ("\n".join(ops) + "\n").encode("ascii")


def build_statutory_pdf_from_sec_feed(feed_payload: dict[str, Any]) -> bytes:
    """Synthesize a multi-page `%PDF-1.4` statutory extract from live SEC EDGAR XBRL facts."""
    company = str(feed_payload.get("company_name") or feed_payload.get("ticker") or "Issuer")
    ticker = str(feed_payload.get("ticker") or "")
    cik = str(feed_payload.get("cik") or "")
    filing = feed_payload.get("latest_filing") or {}
    form = str(filing.get("form") or feed_payload.get("form") or "10-Q")
    filing_date = str(filing.get("filing_date") or feed_payload.get("filing_date") or "")
    report_date = str(filing.get("report_date") or feed_payload.get("report_date") or "")
    accession = str(filing.get("accession_number") or feed_payload.get("accession_number") or "")
    sec_url = str(filing.get("sec_filing_url") or feed_payload.get("sec_filing_url") or "")
    metrics: dict[str, dict[str, Any]] = feed_payload.get("xbrl_metrics") or {}

    header_label = f"{company} ({ticker})  |  CIK {cik}  |  Form {form}"

    page_1_lines = [
        "UNITED STATES SECURITIES AND EXCHANGE COMMISSION — EDGAR XBRL STATUTORY RECORD",
        f"Registrant Name:        {company}",
        f"Exchange Ticker:        {ticker}",
        f"Central Index Key:      {cik}",
        f"Statutory Form:         {form}",
        f"Period End Date:        {report_date or 'N/A'}",
        f"SEC Filing Date:        {filing_date or 'N/A'}",
        f"Accession Number:       {accession or 'N/A'}",
        f"EDGAR Archive URI:      {sec_url}",
        "",
        "AUTHORITATIVE DATA PROVENANCE:",
        "Extracted directly from SEC EDGAR Submissions & CompanyFacts XBRL API (data.sec.gov)",
        "using exact Python decimal.Decimal (ROUND_HALF_UP) arithmetic with zero float rounding.",
    ]

    page_2_lines = [
        "CONDENSED CONSOLIDATED STATEMENTS OF OPERATIONS & MARGIN BRIDGE (US-GAAP XBRL)",
        "Metric                          Current         Prior           Delta (%)    Delta (bps)",
        "----------------------------------------------------------------------------------------",
    ]
    for m_key in (
        "revenue",
        "gross_profit",
        "gross_margin_pct",
        "operating_income",
        "operating_margin_pct",
        "net_income",
    ):
        m = metrics.get(m_key)
        if not m:
            continue
        lbl = str(m.get("label") or m_key)[:30].ljust(30)
        cur = str(m.get("current_value") or "N/A").rjust(14)
        prv = str(m.get("prior_value") or "N/A").rjust(14)
        dpct = f"{m.get('delta_pct')}%".rjust(11)
        dbps = f"{m.get('delta_bps')} bps".rjust(12)
        page_2_lines.append(f"{lbl}  {cur}  {prv}  {dpct}  {dbps}")
        page_2_lines.append(
            f"   XBRL Concept: {m.get('concept')} ({m.get('unit')}) "
            f"[{m.get('prior_period_end')} -> {m.get('current_period_end')}]"
        )

    page_3_lines = [
        "BALANCE SHEET WORKING CAPITAL & OPERATING CASH FLOW DISCLOSURES (US-GAAP XBRL)",
        "Metric                          Current         Prior           Delta (%)    Delta (bps)",
        "----------------------------------------------------------------------------------------",
    ]
    for m_key in ("inventory_net", "operating_cash_flow"):
        m = metrics.get(m_key)
        if not m:
            continue
        lbl = str(m.get("label") or m_key)[:30].ljust(30)
        cur = str(m.get("current_value") or "N/A").rjust(14)
        prv = str(m.get("prior_value") or "N/A").rjust(14)
        dpct = f"{m.get('delta_pct')}%".rjust(11)
        dbps = f"{m.get('delta_bps')} bps".rjust(12)
        page_3_lines.append(f"{lbl}  {cur}  {prv}  {dpct}  {dbps}")
        page_3_lines.append(
            f"   XBRL Concept: {m.get('concept')} ({m.get('unit')}) "
            f"[{m.get('prior_period_end')} -> {m.get('current_period_end')}]"
        )

    pages_spec = [
        ("Item 1 — SEC EDGAR Statutory Filing Cover & Provenance", page_1_lines),
        ("Item 1A — Consolidated Statements of Operations & Margin Bridge", page_2_lines),
        ("Item 2 — Working Capital Inventory & Operating Cash Flow Notes", page_3_lines),
    ]
    total_pages = len(pages_spec)

    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: (
            f"<< /Type /Pages /Kids [ {' '.join(f'{6 + 2 * i} 0 R' for i in range(total_pages))} ] "
            f"/Count {total_pages} >>"
        ).encode("ascii"),
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>",
    }
    res_ref = "/Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >>"

    for idx, (sec_title, lines) in enumerate(pages_spec):
        p_obj = 6 + 2 * idx
        s_obj = 7 + 2 * idx
        stream_bytes = _render_pdf_page_stream(
            running_header=header_label,
            section_title=sec_title,
            body_lines=lines,
            page_num=idx + 1,
            total_pages=total_pages,
        )
        objects[p_obj] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [ 0 0 612 792 ] "
            f"/Resources << {res_ref} >> /Contents {s_obj} 0 R >>"
        ).encode("ascii")
        objects[s_obj] = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii") + stream_bytes + b"endstream"
        )

    max_id = max(objects)
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for oid in range(1, max_id + 1):
        offsets[oid] = len(out)
        out.extend(f"{oid} 0 obj\n".encode("ascii"))
        out.extend(objects[oid])
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {max_id + 1}\n0000000000 65535 f \n".encode("ascii"))
    for oid in range(1, max_id + 1):
        out.extend(f"{offsets[oid]:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def get_live_regulatory_tape() -> dict[str, Any]:
    """Return authoritative regulatory feed registry metadata across SEC EDGAR & SEBI."""
    return {
        "status": "ACTIVE",
        "updated_at_iso": datetime.now(timezone.utc).isoformat(),
        "sec_fair_access_policy": "Compliant User-Agent with 15-minute upstream response cache",
        "supported_sec_lookup_endpoint": "/api/feeds/sec-edgar/lookup?ticker=HPQ",
        "builtin_cik_count": len(BUILTIN_SEC_CIK_DIRECTORY),
        "registries": [
            {
                "dataset_key": "US_10Q",
                "jurisdiction": "United States (SEC EDGAR)",
                "authority": "U.S. Securities and Exchange Commission",
                "accounting_standard": "US-GAAP / XBRL",
                "anchor_issuer": "HP Inc.",
                "ticker": "HPQ",
                "identifier_type": "CIK",
                "identifier": "0000047217",
                "live_feed_supported": True,
                "registry_urls": {
                    "submissions_api": "https://data.sec.gov/submissions/CIK0000047217.json",
                    "xbrl_companyfacts_api": "https://data.sec.gov/api/xbrl/companyfacts/CIK0000047217.json",
                    "edgar_issuer_portal": "https://www.sec.gov/edgar/browse/?CIK=0000047217",
                },
            },
            {
                "dataset_key": "SEBI_LODR",
                "jurisdiction": "India (NSE / BSE — SEBI LODR Regulation 33)",
                "authority": "Securities and Exchange Board of India (SEBI)",
                "accounting_standard": "Ind-AS",
                "anchor_issuer": "Infosys Limited",
                "ticker": "INFY",
                "identifier_type": "CIN",
                "identifier": "L85110KA1981PLC013115",
                "sec_adr_cik": "0001067491",
                "live_feed_supported": True,
                "registry_urls": {
                    "nse_financial_results": "https://www.nseindia.com/companies-listing/corporate-filings-financial-results",
                    "bse_corporate_filings": "https://www.bseindia.com/corporates/Comp_Resultsnew.aspx",
                    "sec_20f_6k_submissions": "https://data.sec.gov/submissions/CIK0001067491.json",
                },
            },
            {
                "dataset_key": "IPO_DRHP",
                "jurisdiction": "India (SEBI ICDR Public Issue Offer Documents)",
                "authority": "Securities and Exchange Board of India (SEBI)",
                "accounting_standard": "Restated Ind-AS",
                "anchor_issuer": "Fractal Analytics Limited",
                "ticker": "FRACTAL",
                "identifier_type": "CIN",
                "identifier": "U72900MH2000PLC125369",
                "live_feed_supported": False,
                "registry_urls": {
                    "sebi_drhp_filings": "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
                },
            },
        ],
    }


# ---------------------------------------------------------------------------
# Unified In-Website Company/Ticker Search & Direct File Resolution
# ---------------------------------------------------------------------------

_REGISTRY_ITEM_RE = re.compile(r"^registry:([a-z0-9_-]{1,32})$", re.IGNORECASE)
_SEC_ITEM_RE = re.compile(r"^sec:([A-Za-z0-9.\-]{1,12})$")


def _default_datasets_dir() -> Path:
    env_ds = os.getenv("VERICALL_DATASETS_DIR", "").strip()
    if env_ds:
        return Path(env_ds)
    repo_candidate = Path(__file__).resolve().parents[2] / "datasets"
    if repo_candidate.exists():
        return repo_candidate
    return Path("/app/datasets")


def _serialize_verified_bundle_item(
    spec: VerifiedRegistryBundleSpec,
    ds_root: Path,
) -> dict[str, Any]:
    item_id = f"registry:{spec.slug}"
    pdf_file = ds_root / spec.pdf_rel_path
    audio_file = ds_root / spec.audio_rel_path
    has_pdf = pdf_file.is_file()
    has_audio = audio_file.is_file()
    return {
        "item_id": item_id,
        "source": "VERIFIED_BUNDLE",
        "dataset_key": spec.dataset_key,
        "ticker": spec.ticker,
        "company_name": spec.company_name,
        "identifier": spec.identifier,
        "jurisdiction_label": spec.jurisdiction_label,
        "fiscal_period": spec.fiscal_period,
        "has_pdf": has_pdf,
        "has_audio": has_audio,
        "pdf_download_url": f"/api/feeds/files/pdf?item_id={item_id}" if has_pdf else None,
        "pdf_filename": spec.pdf_filename if has_pdf else None,
        "audio_download_url": f"/api/feeds/files/audio?item_id={item_id}" if has_audio else None,
        "audio_filename": spec.audio_filename if has_audio else None,
        "external_filing_url": spec.external_filing_url,
    }


def _serialize_sec_live_item(ticker: str, cik10: str, company_name: str) -> dict[str, Any]:
    norm = ticker.strip().upper()
    item_id = f"sec:{norm}"
    return {
        "item_id": item_id,
        "source": "SEC_EDGAR_LIVE",
        "dataset_key": "US_10Q",
        "ticker": norm,
        "company_name": company_name,
        "identifier": f"CIK {cik10}",
        "jurisdiction_label": "SEC EDGAR Live XBRL · US-GAAP",
        "fiscal_period": "Latest 10-Q / 10-K",
        "has_pdf": True,
        "has_audio": False,
        "pdf_download_url": f"/api/feeds/files/pdf?item_id={item_id}",
        "pdf_filename": f"{norm}_SEC_EDGAR_Statutory_Filing.pdf",
        "audio_download_url": None,
        "audio_filename": None,
        "external_filing_url": f"https://www.sec.gov/edgar/browse/?CIK={cik10}",
    }


async def _load_sec_directory_entries(
    client: httpx.AsyncClient | None = None,
) -> list[tuple[str, str, str]]:
    """Return `(ticker, cik10, company_name)` across built-in and cached SEC `company_tickers.json`."""
    global _SEC_DIRECTORY_ENTRIES_CACHE
    now = time.monotonic()
    if (
        _SEC_DIRECTORY_ENTRIES_CACHE is not None
        and (now - _SEC_DIRECTORY_ENTRIES_CACHE[0]) < FEED_CACHE_TTL_SECONDS
    ):
        return _SEC_DIRECTORY_ENTRIES_CACHE[1]

    merged: dict[str, tuple[str, str]] = dict(BUILTIN_SEC_ISSUER_METADATA)

    should_try_remote = client is not None or (
        os.getenv("ADK_EVAL_MODE", "").strip().lower() not in {"1", "true", "yes", "on"}
        and os.getenv("VERICALL_USE_MEMORY_STORE", "").strip().lower() not in {"1", "true", "yes", "on"}
    )

    if should_try_remote:
        owns_client = client is None
        active = client or httpx.AsyncClient(follow_redirects=True)
        try:
            resp = await active.get(
                SEC_TICKERS_DIRECTORY_URL,
                headers=_sec_headers(),
                timeout=2.5,
            )
            if resp.status_code == 200:
                raw_dir = resp.json()
                if isinstance(raw_dir, dict):
                    for entry in raw_dir.values():
                        if not isinstance(entry, dict):
                            continue
                        sym = str(entry.get("ticker") or "").strip().upper()
                        title = str(entry.get("title") or "").strip()
                        raw_cik = entry.get("cik_str")
                        if not sym or raw_cik is None:
                            continue
                        try:
                            cik10 = f"{int(raw_cik):010d}"
                        except (TypeError, ValueError):
                            continue
                        if sym not in merged:
                            merged[sym] = (cik10, title or sym)
                    if client is None:
                        _SEC_DIRECTORY_ENTRIES_CACHE = (
                            now,
                            [(s, c, t) for s, (c, t) in merged.items()],
                        )
        except Exception:
            pass
        finally:
            if owns_client:
                await active.aclose()

    return [(s, c, t) for s, (c, t) in merged.items()]


def _match_score(
    query_lower: str,
    query_digits: str,
    *,
    ticker: str,
    company_name: str,
    identifier: str,
    extra_haystack: str = "",
) -> int:
    t_low = ticker.lower()
    c_low = company_name.lower()
    id_low = identifier.lower()
    id_digits = re.sub(r"\D+", "", identifier).lstrip("0")

    if query_lower == t_low or query_lower == id_low:
        return 100
    if query_digits and len(query_digits) >= 4:
        q_stripped = query_digits.lstrip("0")
        if q_stripped and q_stripped == id_digits:
            return 98
        if query_digits in re.sub(r"\D+", "", identifier):
            return 90
    if t_low.startswith(query_lower):
        return 85
    if c_low.startswith(query_lower):
        return 75
    if query_lower in c_low:
        return 65
    if query_lower in id_low or (extra_haystack and query_lower in extra_haystack.lower()):
        return 50
    return 0


async def search_regulatory_filings(
    query: str = "",
    *,
    limit: int = 15,
    datasets_dir: Path | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Search verified multi-jurisdiction filing/audio bundles and live SEC EDGAR issuers."""
    clamped_limit = max(1, min(50, int(limit)))
    ds_root = datasets_dir or _default_datasets_dir()
    raw_q = query or ""
    clean_q = raw_q.strip()

    bundle_items = [_serialize_verified_bundle_item(spec, ds_root) for spec in VERIFIED_REGISTRY_BUNDLES]
    bundle_items = [b for b in bundle_items if b["has_pdf"] or b["has_audio"]]

    if not clean_q:
        results: list[dict[str, Any]] = list(bundle_items)
        bundle_tickers = {b["ticker"] for b in results}
        for sym in _DEFAULT_FEATURED_SEC_TICKERS:
            if len(results) >= clamped_limit:
                break
            if sym in bundle_tickers or sym not in BUILTIN_SEC_ISSUER_METADATA:
                continue
            cik10, title = BUILTIN_SEC_ISSUER_METADATA[sym]
            results.append(_serialize_sec_live_item(sym, cik10, title))
        sliced = results[:clamped_limit]
        return {
            "query": raw_q,
            "total": len(sliced),
            "results": sliced,
        }

    force_sec_only = clean_q.lower().startswith("sec:")
    effective_q = clean_q[4:].strip() if force_sec_only else clean_q
    q_low = effective_q.lower()
    q_digits = re.sub(r"\D+", "", effective_q)

    matched_bundles: list[tuple[int, dict[str, Any]]] = []
    if not force_sec_only and q_low:
        for b_item in bundle_items:
            score = _match_score(
                q_low,
                q_digits,
                ticker=str(b_item["ticker"]),
                company_name=str(b_item["company_name"]),
                identifier=str(b_item["identifier"]),
                extra_haystack=(
                    f"{b_item['item_id']} {b_item['dataset_key']} {b_item['jurisdiction_label']}"
                ),
            )
            if score > 0:
                matched_bundles.append((score, b_item))
        matched_bundles.sort(key=lambda pair: (-pair[0], pair[1]["ticker"]))

    ordered_bundles = [item for _, item in matched_bundles]
    shown_tickers = set() if force_sec_only else {b["ticker"] for b in ordered_bundles}

    sec_entries = await _load_sec_directory_entries(client=client)
    matched_sec: list[tuple[int, str, str, str]] = []
    if q_low:
        for sym, cik10, title in sec_entries:
            if sym in shown_tickers:
                continue
            score = _match_score(
                q_low,
                q_digits,
                ticker=sym,
                company_name=title,
                identifier=f"CIK {cik10}",
            )
            if score > 0:
                matched_sec.append((score, sym, cik10, title))
    else:
        for sym in _DEFAULT_FEATURED_SEC_TICKERS:
            if sym in BUILTIN_SEC_ISSUER_METADATA:
                c10, ttl = BUILTIN_SEC_ISSUER_METADATA[sym]
                matched_sec.append((50, sym, c10, ttl))

    matched_sec.sort(key=lambda row: (-row[0], len(row[1]), row[1]))
    sec_serialized = [
        _serialize_sec_live_item(sym, cik10, title)
        for _, sym, cik10, title in matched_sec[:clamped_limit]
    ]

    combined = (ordered_bundles + sec_serialized)[:clamped_limit]
    return {
        "query": raw_q,
        "total": len(combined),
        "results": combined,
    }


def parse_feed_item_id(item_id: str) -> tuple[str, str]:
    """Parse and validate `registry:<slug>` or `sec:<TICKER>` identifier."""
    cleaned = (item_id or "").strip()
    if not cleaned:
        raise InvalidFeedItemIdError("Query parameter 'item_id' is required.")

    reg_match = _REGISTRY_ITEM_RE.fullmatch(cleaned)
    if reg_match:
        return "registry", reg_match.group(1).lower()

    sec_match = _SEC_ITEM_RE.fullmatch(cleaned)
    if sec_match:
        return "sec", validate_and_normalize_ticker(sec_match.group(1))

    raise InvalidFeedItemIdError(
        f"Invalid item_id {item_id!r}. Expected 'registry:<issuer>' or 'sec:<TICKER>'."
    )


def resolve_registry_bundle_download(
    slug: str,
    *,
    kind: str,
    datasets_dir: Path | None = None,
) -> tuple[bytes, str, str]:
    """Resolve raw bytes, MIME type, and download filename for a `registry:<slug>` item."""
    spec = _REGISTRY_BUNDLES_BY_SLUG.get(slug.lower())
    if spec is None:
        raise FeedItemNotFoundError(f"Unknown verified registry bundle 'registry:{slug}'.")

    ds_root = datasets_dir or _default_datasets_dir()
    if kind == "pdf":
        target = ds_root / spec.pdf_rel_path
        if not target.is_file():
            raise FeedItemNotFoundError(
                f"Statutory PDF file for 'registry:{slug}' is not present on disk."
            )
        return target.read_bytes(), "application/pdf", spec.pdf_filename

    if kind == "audio":
        target = ds_root / spec.audio_rel_path
        if not target.is_file():
            raise FeedItemNotFoundError(
                f"Call audio recording for 'registry:{slug}' is not present on disk."
            )
        data = target.read_bytes()
        mime = "audio/mpeg" if target.name.lower().endswith(".mp3") else "audio/wav"
        return data, mime, spec.audio_filename

    raise InvalidFeedItemIdError(f"Unsupported download kind {kind!r}.")
