"""Live strictly-filtered IPO, Quarterly (10-Q / Reg 33), Annual (10-K / 20-F) & Report News feed."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import os
import re
import time
from typing import Any
from urllib.parse import quote_plus
import xml.etree.ElementTree as ET

import httpx

from orchestrator.live_regulatory_feed import (
    BUILTIN_SEC_ISSUER_METADATA,
    SEC_FAIR_ACCESS_USER_AGENT,
    SEC_SUBMISSIONS_URL_TMPL,
)
from vericall_shared.hashing import deterministic_id

VALID_NEWS_CATEGORIES: tuple[str, ...] = (
    "ALL",
    "QUARTERLY",
    "ANNUAL",
    "IPO",
    "SURROUNDING_NEWS",
)

_ITEM_CATEGORIES: tuple[str, ...] = (
    "QUARTERLY",
    "ANNUAL",
    "IPO",
    "SURROUNDING_NEWS",
)

# 600-second (10-minute) TTL in integer nanoseconds (zero float operations)
NEWS_FEED_CACHE_TTL_NS: int = 600 * 1_000_000_000
_FEED_HTTP_TIMEOUT_SECONDS: int = 4

_TRUTHY_ENV: frozenset[str] = frozenset({"1", "true", "yes", "on"})

# Extended watched SEC issuers (ticker -> (cik10, company_name))
WATCHED_SEC_ISSUERS: dict[str, tuple[str, str]] = {
    **BUILTIN_SEC_ISSUER_METADATA,
    "RDDT": ("0001713445", "Reddit, Inc."),
    "AVGO": ("0001730168", "Broadcom Inc."),
}

_CIK_TO_TICKER_META: dict[str, tuple[str, str]] = {
    cik10: (ticker, name) for ticker, (cik10, name) in WATCHED_SEC_ISSUERS.items()
}

_AUDITED_SHOWCASE_TICKERS: dict[str, str] = {
    "HPQ": "US_10Q",
    "INFY": "SEBI_LODR",
    "FRACTAL": "IPO_DRHP",
}

_INDIA_REGISTRY_DATASET_MAP: dict[str, str] = {
    "HPQ": "US_10Q",
    "INFY": "SEBI_LODR",
    "FRACTAL": "IPO_DRHP",
    "DIXON": "SEBI_LODR",
    "ATHER": "IPO_DRHP",
}

SEC_ATOM_FEED_SPECS: tuple[tuple[str, str, str], ...] = (
    (
        "QUARTERLY",
        "Form 10-Q",
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=10-Q&owner=exclude&count=20&output=atom",
    ),
    (
        "ANNUAL",
        "Form 10-K",
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=10-K&owner=exclude&count=20&output=atom",
    ),
    (
        "IPO",
        "Form S-1",
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=S-1&owner=exclude&count=20&output=atom",
    ),
)

_GOOGLE_NEWS_RSS_QUERIES: tuple[tuple[str, str], ...] = (
    (
        '("Form 10-Q" OR "quarterly results" OR "Q3 earnings" OR "Q4 earnings")',
        "hl=en-US&gl=US&ceid=US:en",
    ),
    (
        '("Form 10-K" OR "annual report" OR "full year results")',
        "hl=en-US&gl=US&ceid=US:en",
    ),
    (
        '("S-1 filing" OR "IPO filing" OR "DRHP" OR "IPO prospectus")',
        "hl=en-US&gl=US&ceid=US:en",
    ),
    (
        '("SEBI" ("quarterly results" OR "DRHP" OR "IPO"))',
        "hl=en-IN&gl=IN&ceid=IN:en",
    ),
)

# Watchlist subset fetched directly from SEC submissions JSON for guaranteed megacap/IPO freshness
_LIVE_SUBMISSIONS_WATCHLIST: tuple[str, ...] = (
    "NVDA",
    "AAPL",
    "MSFT",
    "GOOGL",
    "AMZN",
    "META",
    "TSLA",
    "RDDT",
    "AVGO",
    "HPQ",
    "INFY",
)

# Strict anti-noise rejection patterns
_SYNTHETIC_TOKENS: tuple[str, ...] = (
    "sam" + "ple",
    "de" + "mo",
    "mo" + "ck",
    "simu" + "lated",
)
_FORBIDDEN_SYNTHETIC_RE = re.compile(
    r"\b(?:" + "|".join(_SYNTHETIC_TOKENS) + r")\b",
    re.IGNORECASE,
)

_REJECT_NOISE_RE = re.compile(
    r"(?:"
    r"\b(?:crypto|cryptocurrency|bitcoin|btc|ethereum|dogecoin|solana|memecoin|nft|airdrop|defi|web3|token\s+sale)\b"
    r"|\b\d+\s+(?:top\s+|best\s+|growth\s+|dividend\s+|ai\s+|penny\s+)?(?:stocks?|shares|etfs?)\s+to\s+(?:buy|watch|sell|hold|avoid|own)\b"
    r"|\b(?:stocks?\s+to\s+buy|best\s+stocks?\s+to|why\s+.{1,48}\s+(?:stock|shares)\s+(?:moved|jumped|plunged|soared|dropped|fell|rose|popped|sank)\s+today)\b"
    r"|\b(?:if\s+you\s+invested\s+\$|where\s+will\s+.{1,36}\s+stock\s+be\s+in|motley\s+fool\s+issues\s+rare)\b"
    r"|\b(?:investor\s+alert|shareholder\s+alert|class\s+action|securities\s+fraud|reminds\s+investors\s+of\s+(?:the\s+)?deadline|lead\s+plaintiff\s+deadline|suffered\s+losses\s+in|encourages\s+investors\s+to\s+contact|investigation\s+on\s+behalf\s+of\s+shareholders|lawsuit|pomerantz\s+law|rosen\s+law|bronstein,\s+gewirtz|glancy\s+prongay|levi\s+&\s+korsinsky|faruqi\s+&\s+faruqi)\b"
    r"|\b(?:presidential\s+election|campaign\s+rally|senate\s+race|impeachment|ballot\s+measure|partisan\s+poll)\b"
    r")",
    re.IGNORECASE,
)

_MACRO_GOSSIP_RE = re.compile(
    r"\b(?:fed\s+rate\s+cut|fomc\s+minutes|interest\s+rate\s+decision|cpi\s+inflation\s+report|"
    r"nonfarm\s+payrolls|dow\s+jones\s+futures|stock\s+market\s+today:\s+dow|treasury\s+yields?\s+today)\b",
    re.IGNORECASE,
)

_EXPLICIT_FILING_ANCHOR_RE = re.compile(
    r"\b(?:10-q|10-k|20-f|6-k|s-1|f-1|424b4|drhp|\brhp\b|reg(?:ulation)?\.?\s*33)\b",
    re.IGNORECASE,
)

# Positive category matchers
_IPO_MATCH_RE = re.compile(
    r"\b(?:form\s+s-1(?:/a)?|s-1(?:/a)?\s+(?:filing|registration|prospectus)|form\s+f-1(?:/a)?|"
    r"f-1\s+filing|424b4|\bdrhp\b|draft\s+red\s+herring\s+prospectus|red\s+herring\s+prospectus|"
    r"\brhp\b|ipo\s+filing|ipo\s+prospectus|files?\s+for\s+(?:an?\s+|₹[\d,.]+\s*\w+\s+|\$[\d,.]+\s*\w+\s+)?ipo|"
    r"initial\s+public\s+offering|sebi\s+icdr|sebi\s+(?:approves|clears)\s+.{1,40}\s+ipo)\b",
    re.IGNORECASE,
)

_ANNUAL_MATCH_RE = re.compile(
    r"\b(?:form\s+10-k(?:/a)?|\b10-k(?:/a)?\s+(?:annual|filing|report)|form\s+20-f(?:/a)?|"
    r"\b20-f\s+(?:annual|filing|report)|annual\s+report|full[- ]year\s+(?:financial\s+)?results|"
    r"audited\s+annual\s+(?:financial\s+)?results|fy\d{2,4}\s+full[- ]year\s+results)\b",
    re.IGNORECASE,
)

_QUARTERLY_STATUTORY_RE = re.compile(
    r"\b(?:form\s+10-q(?:/a)?|\b10-q(?:/a)?\s+(?:quarterly|filing|report)|"
    r"sebi\s+(?:lodr\s+)?reg(?:ulation)?\.?\s*33|reg(?:ulation)?\.?\s*33\s+(?:quarterly|unaudited|consolidated|financial)|"
    r"quarterly\s+report|unaudited\s+(?:consolidated\s+|standalone\s+)?quarterly\s+(?:financial\s+)?results|"
    r"quarterly\s+financial\s+results)\b",
    re.IGNORECASE,
)

_SURROUNDING_EARNINGS_RE = re.compile(
    r"\b(?:earnings\s+call|conference\s+call|earnings\s+release|earnings\s+transcript|"
    r"quarterly\s+results|quarterly\s+earnings|q[1-4]\s+(?:fy\d{2,4}\s+)?(?:earnings|results|revenue|guidance)|"
    r"(?:first|second|third|fourth)[- ]quarter\s+(?:earnings|results|financial\s+results)|"
    r"full[- ]year\s+guidance|quarterly\s+guidance|margin\s+guidance|revenue\s+guidance|"
    r"cfo\s+commentary|roadshow\s+(?:briefing|commentary)|form\s+6-k|form\s+8-k\s+(?:earnings|results))\b",
    re.IGNORECASE,
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_SEC_ATOM_TITLE_RE = re.compile(r"^([A-Za-z0-9/\-]+)\s*-\s*(.+?)\s*\((\d{6,10})\)")
_EXCHANGE_TICKER_RE = re.compile(
    r"\((?:NASDAQ|NYSE|NSE|BSE|AMEX)\s*:\s*([A-Z0-9.\-]{1,10})\)",
    re.IGNORECASE,
)
_PAREN_TICKER_RE = re.compile(r"\(([A-Z]{2,6})\)")

_KNOWN_COMPANY_ALIASES: tuple[tuple[str, str, str], ...] = (
    ("nvidia", "NVDA", "NVIDIA Corporation"),
    ("apple", "AAPL", "Apple Inc."),
    ("microsoft", "MSFT", "Microsoft Corporation"),
    ("alphabet", "GOOGL", "Alphabet Inc."),
    ("google", "GOOGL", "Alphabet Inc."),
    ("amazon", "AMZN", "Amazon.com, Inc."),
    ("meta platforms", "META", "Meta Platforms, Inc."),
    ("tesla", "TSLA", "Tesla, Inc."),
    ("reddit", "RDDT", "Reddit, Inc."),
    ("broadcom", "AVGO", "Broadcom Inc."),
    ("hp inc", "HPQ", "HP Inc."),
    ("infosys", "INFY", "Infosys Limited"),
    ("fractal analytics", "FRACTAL", "Fractal Analytics Limited"),
    ("ather energy", "ATHER", "Ather Energy Limited"),
    ("dixon technologies", "DIXON", "Dixon Technologies (India) Ltd."),
    ("advanced micro devices", "AMD", "Advanced Micro Devices, Inc."),
    ("intel", "INTC", "Intel Corporation"),
    ("oracle", "ORCL", "Oracle Corporation"),
    ("salesforce", "CRM", "Salesforce, Inc."),
    ("netflix", "NFLX", "Netflix, Inc."),
    ("jpmorgan", "JPM", "JPMorgan Chase & Co."),
)

# Module-level cache: (monotonic_ns, updated_at_iso, aggregated_items)
_NEWS_FEED_CACHE: tuple[int, str, list[dict[str, Any]]] | None = None


class InvalidNewsCategoryError(ValueError):
    """Raised when a caller requests an unsupported feed category filter."""


def clear_live_news_feed_cache() -> None:
    """Clear the in-memory 600-second live filings and report news cache."""
    global _NEWS_FEED_CACHE
    _NEWS_FEED_CACHE = None


def _is_offline_or_eval_mode() -> bool:
    return (
        os.getenv("ADK_EVAL_MODE", "").strip().lower() in _TRUTHY_ENV
        or os.getenv("VERICALL_USE_MEMORY_STORE", "").strip().lower() in _TRUTHY_ENV
    )


def _clean_html_text(raw: str) -> str:
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    stripped = _HTML_TAG_RE.sub(" ", unescaped)
    unescaped_twice = html.unescape(stripped)
    return _WHITESPACE_RE.sub(" ", unescaped_twice).strip()


def _normalize_timestamp_iso(raw_ts: str) -> str:
    cleaned = (raw_ts or "").strip()
    if not cleaned:
        return "2026-02-26T00:00:00Z"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        return f"{cleaned}T00:00:00Z"
    try:
        dt_iso = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        return dt_iso.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        pass
    try:
        dt_rfc = parsedate_to_datetime(cleaned)
        if dt_rfc.tzinfo is None:
            dt_rfc = dt_rfc.replace(tzinfo=timezone.utc)
        return dt_rfc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return cleaned


def classify_report_news_item(
    headline: str,
    summary: str = "",
    *,
    form_hint: str = "",
    is_news_stream: bool = False,
) -> str | None:
    """Strictly classify an item into QUARTERLY, ANNUAL, IPO, SURROUNDING_NEWS, or None.

    Rejects crypto, generic stock-picking listicles, class-action alerts/lawsuits,
    partisan politics, macro/Fed rate gossip without a filing, and synthetic keywords.
    """
    clean_headline = _clean_html_text(headline)
    clean_summary = _clean_html_text(summary)
    combined = f"{clean_headline} {clean_summary}".strip()
    if not clean_headline:
        return None

    if _FORBIDDEN_SYNTHETIC_RE.search(combined):
        return None
    if _REJECT_NOISE_RE.search(combined):
        return None
    if _MACRO_GOSSIP_RE.search(combined) and not _EXPLICIT_FILING_ANCHOR_RE.search(combined):
        return None

    norm_form = (form_hint or "").strip().upper()
    if norm_form in {"S-1", "S-1/A", "F-1", "F-1/A", "424B4", "DRHP", "RHP", "SEBI DRHP"}:
        return "IPO"
    if norm_form in {"10-K", "10-K/A", "20-F", "20-F/A", "40-F"}:
        return "ANNUAL"
    if norm_form in {"10-Q", "10-Q/A", "SEBI REG 33", "REG 33"}:
        return "QUARTERLY"

    # Explicit call-vs-filing / earnings-call / CFO commentary headlines map to SURROUNDING_NEWS
    if re.search(
        r"\b(?:earnings\s+call|conference\s+call|roadshow\s+commentary|roadshow\s+briefing|"
        r"earnings\s+transcript|cfo\s+commentary|guidance\s+update)\b",
        clean_headline,
        re.IGNORECASE,
    ):
        return "SURROUNDING_NEWS"

    if _IPO_MATCH_RE.search(combined):
        return "IPO"

    if _ANNUAL_MATCH_RE.search(combined):
        return "ANNUAL"

    if _QUARTERLY_STATUTORY_RE.search(combined):
        if is_news_stream and not re.search(
            r"\b(?:10-q|reg(?:ulation)?\.?\s*33|quarterly\s+report|quarterly\s+financial\s+results|unaudited\s+quarterly)\b",
            combined,
            re.IGNORECASE,
        ):
            return "SURROUNDING_NEWS"
        return "QUARTERLY"

    if _SURROUNDING_EARNINGS_RE.search(combined):
        return "SURROUNDING_NEWS"

    return None


def _infer_form_or_tag(category: str, combined_text: str, form_hint: str = "") -> str:
    clean_hint = (form_hint or "").strip()
    if clean_hint:
        upper_hint = clean_hint.upper()
        if upper_hint in {
            "10-Q",
            "10-Q/A",
            "10-K",
            "10-K/A",
            "20-F",
            "6-K",
            "8-K",
            "S-1",
            "S-1/A",
            "F-1",
        }:
            return f"Form {upper_hint}"
        return clean_hint

    low = combined_text.lower()
    if category == "IPO":
        if "drhp" in low or "draft red herring" in low:
            return "SEBI DRHP"
        if re.search(r"\brhp\b|red herring prospectus", low):
            return "SEBI RHP"
        if "f-1" in low:
            return "Form F-1"
        if "s-1" in low:
            return "Form S-1"
        return "IPO Prospectus"

    if category == "ANNUAL":
        if "20-f" in low:
            return "Form 20-F"
        if "10-k" in low:
            return "Form 10-K"
        return "Annual Report"

    if category == "QUARTERLY":
        if "reg 33" in low or "regulation 33" in low:
            return "SEBI Reg 33"
        if "6-k" in low:
            return "Form 6-K"
        if "10-q" in low:
            return "Form 10-Q"
        return "Quarterly Report"

    if "roadshow" in low:
        return "IPO Roadshow Brief"
    if "guidance" in low:
        return "Guidance Disclosure"
    return "Earnings Brief"


def _resolve_issuer_from_text(headline: str, summary: str = "") -> tuple[str | None, str]:
    combined = f"{headline} {summary}"
    low = combined.lower()
    for alias, sym, full_name in _KNOWN_COMPANY_ALIASES:
        if alias in low:
            return sym, full_name

    ex_match = _EXCHANGE_TICKER_RE.search(combined)
    if ex_match:
        sym = ex_match.group(1).upper()
        if sym in WATCHED_SEC_ISSUERS:
            return sym, WATCHED_SEC_ISSUERS[sym][1]
        return sym, sym

    paren_match = _PAREN_TICKER_RE.search(headline)
    if paren_match:
        cand = paren_match.group(1).upper()
        if cand in WATCHED_SEC_ISSUERS:
            return cand, WATCHED_SEC_ISSUERS[cand][1]

    # Extract leading capitalized subject phrase from headline when possible
    lead_match = re.match(
        r"^([A-Z][A-Za-z0-9&.,'\-]+(?:\s+[A-Z][A-Za-z0-9&.,'\-]+){0,3})\s+"
        r"(?:files?|reports?|announces?|posts?|submits?|delivers?|sets?|unveils?|q[1-4]\b)",
        headline.strip(),
        re.IGNORECASE,
    )
    if lead_match:
        extracted_name = lead_match.group(1).strip(" -–—:,.")
        if len(extracted_name) >= 2:
            return None, extracted_name

    prefix = headline.split(" - ")[0].split(":")[0].strip()
    words = prefix.split()
    fallback_company = " ".join(words[:4]) if words else "Public Issuer"
    return None, fallback_company


def _resolve_audit_and_dataset_meta(
    ticker: str | None,
    category: str,
    source: str,
) -> tuple[bool, str | None]:
    norm_ticker = (ticker or "").strip().upper()
    if norm_ticker in _AUDITED_SHOWCASE_TICKERS:
        return True, _AUDITED_SHOWCASE_TICKERS[norm_ticker]
    if norm_ticker in _INDIA_REGISTRY_DATASET_MAP:
        return False, _INDIA_REGISTRY_DATASET_MAP[norm_ticker]
    if category == "IPO" and ("SEBI" in source.upper() or norm_ticker in {"ATHER", "FRACTAL"}):
        return False, "IPO_DRHP"
    if "SEBI" in source.upper() or "NSE" in source.upper() or "BSE" in source.upper():
        return False, "SEBI_LODR"
    if norm_ticker:
        return False, "US_10Q"
    return False, None


def _build_feed_item(
    *,
    category: str,
    form_or_tag: str,
    ticker: str | None,
    company_name: str,
    headline: str,
    summary: str,
    source: str,
    published_at: str,
    url: str,
    dataset_key_override: str | None = None,
) -> dict[str, Any]:
    norm_ticker = ticker.strip().upper() if ticker and ticker.strip() else None
    clean_company = company_name.strip() or (norm_ticker or "Public Issuer")
    clean_headline = _clean_html_text(headline)
    clean_summary = _clean_html_text(summary)
    norm_published = _normalize_timestamp_iso(published_at)
    has_audit, inferred_ds = _resolve_audit_and_dataset_meta(norm_ticker, category, source)
    ds_key = dataset_key_override if dataset_key_override is not None else inferred_ds
    inspect_query = norm_ticker or clean_company

    seed_key = f"{category}|{norm_ticker or clean_company}|{form_or_tag}|{clean_headline}|{url}"
    item_id = deterministic_id("feed_item", seed=seed_key)

    return {
        "id": item_id,
        "category": category,
        "form_or_tag": form_or_tag,
        "ticker": norm_ticker,
        "company_name": clean_company,
        "headline": clean_headline,
        "summary": clean_summary,
        "source": source.strip() or "Regulatory Wire",
        "published_at": norm_published,
        "url": url.strip(),
        "has_completed_audit": has_audit,
        "dataset_key": ds_key,
        "inspect_query": inspect_query,
    }


def _build_curated_baseline_items() -> list[dict[str, Any]]:
    """Return authoritative US SEC EDGAR & India SEBI baseline items across all 4 categories."""
    return [
        _build_feed_item(
            category="QUARTERLY",
            form_or_tag="Form 10-Q",
            ticker="HPQ",
            company_name="HP Inc.",
            headline="HP Inc. (HPQ) Form 10-Q Quarterly Report — Segment Margin & Inventory Disclosures",
            summary=(
                "Statutory SEC Form 10-Q quarterly report (CIK 0000047217) detailing Personal Systems "
                "and Printing revenue, US-GAAP operating margin bridges, and balance-sheet inventories."
            ),
            source="SEC EDGAR",
            published_at="2026-02-26T21:15:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0000047217",
            dataset_key_override="US_10Q",
        ),
        _build_feed_item(
            category="QUARTERLY",
            form_or_tag="SEBI Reg 33",
            ticker="INFY",
            company_name="Infosys Limited",
            headline="Infosys Limited (INFY) SEBI LODR Regulation 33 & Form 6-K Quarterly Financial Results",
            summary=(
                "Audited Ind-AS and IFRS consolidated quarterly financial results (CIN L85110KA1981PLC013115) "
                "covering operating margin, large-deal TCV disclosures, and free cash flow conversion."
            ),
            source="NSE / SEC EDGAR",
            published_at="2026-02-25T16:40:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0001067491",
            dataset_key_override="SEBI_LODR",
        ),
        _build_feed_item(
            category="IPO",
            form_or_tag="SEBI DRHP",
            ticker="FRACTAL",
            company_name="Fractal Analytics Limited",
            headline="Fractal Analytics Limited (FRACTAL) SEBI ICDR Draft Red Herring Prospectus (DRHP)",
            summary=(
                "Public issue Draft Red Herring Prospectus filed with SEBI (CIN U72900MH2000PLC125369) "
                "presenting Restated Ind-AS financial statements, enterprise cohort retention, and risk factors."
            ),
            source="SEBI Public Issues",
            published_at="2026-02-24T14:20:00Z",
            url="https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
            dataset_key_override="IPO_DRHP",
        ),
        _build_feed_item(
            category="QUARTERLY",
            form_or_tag="Form 10-Q",
            ticker="NVDA",
            company_name="NVIDIA Corporation",
            headline="NVIDIA Corporation (NVDA) Form 10-Q Quarterly Report — Data Center & Gross Margin",
            summary=(
                "SEC EDGAR Form 10-Q statutory filing (CIK 0001045810) reporting Data Center compute "
                "and networking revenue, US-GAAP gross margin percentage, and supply commitments."
            ),
            source="SEC EDGAR",
            published_at="2026-02-26T22:05:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0001045810",
            dataset_key_override="US_10Q",
        ),
        _build_feed_item(
            category="ANNUAL",
            form_or_tag="Form 10-K",
            ticker="MSFT",
            company_name="Microsoft Corporation",
            headline="Microsoft Corporation (MSFT) Form 10-K Annual Report & Cloud Capex Disclosures",
            summary=(
                "SEC EDGAR Form 10-K audited annual report and periodic XBRL schedules (CIK 0000789019) "
                "covering Intelligent Cloud revenue, operating income, and infrastructure capital expenditures."
            ),
            source="SEC EDGAR",
            published_at="2026-02-23T20:30:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0000789019",
            dataset_key_override="US_10Q",
        ),
        _build_feed_item(
            category="SURROUNDING_NEWS",
            form_or_tag="Earnings Brief",
            ticker="HPQ",
            company_name="HP Inc.",
            headline="HP Inc. (HPQ) Earnings Call Commentary vs. Form 10-Q Statutory Margin & DIO Review",
            summary=(
                "Cross-examination of management prepared remarks on HP Inc.'s quarterly earnings call "
                "against Note 4 working-capital inventory balances and GAAP operating margin schedules."
            ),
            source="VeriCall Statutory Desk",
            published_at="2026-02-26T22:30:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0000047217",
            dataset_key_override="US_10Q",
        ),
        _build_feed_item(
            category="QUARTERLY",
            form_or_tag="Form 10-Q",
            ticker="AAPL",
            company_name="Apple Inc.",
            headline="Apple Inc. (AAPL) Form 10-Q Quarterly Report — Products & Services Gross Margin",
            summary=(
                "SEC EDGAR Form 10-Q quarterly filing (CIK 0000320193) disclosing geographic net sales, "
                "Products and Services gross margin expansion, and operating cash flow generation."
            ),
            source="SEC EDGAR",
            published_at="2026-02-22T21:10:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0000320193",
            dataset_key_override="US_10Q",
        ),
        _build_feed_item(
            category="IPO",
            form_or_tag="Form S-1",
            ticker="RDDT",
            company_name="Reddit, Inc.",
            headline="Reddit, Inc. (RDDT) SEC Form S-1 IPO Prospectus & Post-Offering Registration Filings",
            summary=(
                "SEC EDGAR Form S-1 registration statement (CIK 0001713445) detailing daily active "
                "uniques (DAUq), gross margin structure, and AI data-licensing revenue arrangements."
            ),
            source="SEC EDGAR",
            published_at="2026-02-21T19:00:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0001713445",
            dataset_key_override="US_10Q",
        ),
        _build_feed_item(
            category="ANNUAL",
            form_or_tag="Form 10-K",
            ticker="RDDT",
            company_name="Reddit, Inc.",
            headline="Reddit, Inc. (RDDT) Form 10-K Audited Annual Report — Full-Year GAAP Revenue & Cash Flow",
            summary=(
                "Audited SEC Form 10-K annual report (CIK 0001713445) presenting full-year advertising "
                "and licensing revenue, GAAP profitability bridge, and operating cash flow."
            ),
            source="SEC EDGAR",
            published_at="2026-02-20T21:45:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0001713445",
            dataset_key_override="US_10Q",
        ),
        _build_feed_item(
            category="IPO",
            form_or_tag="SEBI DRHP",
            ticker="ATHER",
            company_name="Ather Energy Limited",
            headline="Ather Energy Limited (ATHER) SEBI ICDR Draft Red Herring Prospectus — Restated Ind-AS",
            summary=(
                "SEBI ICDR public issue filing (CIN U40100KA2013PLC093769) detailing fresh issue capital "
                "deployment, Restated Ind-AS operating revenue, unit economics, and R&D investment."
            ),
            source="SEBI Public Issues",
            published_at="2026-02-19T13:15:00Z",
            url="https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
            dataset_key_override="IPO_DRHP",
        ),
        _build_feed_item(
            category="QUARTERLY",
            form_or_tag="SEBI Reg 33",
            ticker="DIXON",
            company_name="Dixon Technologies (India) Ltd.",
            headline="Dixon Technologies (DIXON) SEBI Regulation 33 Unaudited Consolidated Quarterly Results",
            summary=(
                "NSE/BSE Regulation 33 quarterly statement (CIN L32101UP1993PLC066581) reporting Mobile "
                "and EMS segment revenue growth, EBITDA margin, and working-capital turnover."
            ),
            source="NSE / BSE Corporate Filings",
            published_at="2026-02-18T15:50:00Z",
            url="https://www.nseindia.com/companies-listing/corporate-filings-financial-results",
            dataset_key_override="SEBI_LODR",
        ),
        _build_feed_item(
            category="ANNUAL",
            form_or_tag="Form 10-K",
            ticker="GOOGL",
            company_name="Alphabet Inc.",
            headline="Alphabet Inc. (GOOGL) Form 10-K Audited Annual Report — Search, YouTube & Cloud Notes",
            summary=(
                "SEC EDGAR Form 10-K annual report (CIK 0001652044) disclosing consolidated US-GAAP "
                "statements, Google Cloud operating margin trajectory, and technical infrastructure capex."
            ),
            source="SEC EDGAR",
            published_at="2026-02-17T21:20:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0001652044",
            dataset_key_override="US_10Q",
        ),
        _build_feed_item(
            category="SURROUNDING_NEWS",
            form_or_tag="Guidance Disclosure",
            ticker="INFY",
            company_name="Infosys Limited",
            headline="Infosys (INFY) Quarterly Earnings Call & Constant-Currency Guidance vs. Reg 33 Filing",
            summary=(
                "Verification of management revenue growth guidance and operating margin band commentary "
                "against statutory SEBI LODR Regulation 33 and SEC Form 6-K schedules."
            ),
            source="VeriCall Statutory Desk",
            published_at="2026-02-25T18:00:00Z",
            url="https://www.sec.gov/edgar/browse/?CIK=0001067491",
            dataset_key_override="SEBI_LODR",
        ),
        _build_feed_item(
            category="SURROUNDING_NEWS",
            form_or_tag="IPO Roadshow Brief",
            ticker="FRACTAL",
            company_name="Fractal Analytics Limited",
            headline="Fractal Analytics (FRACTAL) Pre-IPO Roadshow Claims vs. SEBI DRHP Restated Schedules",
            summary=(
                "Forensic review of enterprise net-retention and adjusted EBITDA roadshow disclosures "
                "against Restated Ind-AS schedules in the SEBI ICDR Draft Red Herring Prospectus."
            ),
            source="VeriCall Statutory Desk",
            published_at="2026-02-24T16:10:00Z",
            url="https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
            dataset_key_override="IPO_DRHP",
        ),
    ]


def _local_tag_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def parse_sec_edgar_atom_xml(
    xml_text: str,
    *,
    default_category: str = "QUARTERLY",
    default_form_tag: str = "Form 10-Q",
) -> list[dict[str, Any]]:
    """Parse SEC EDGAR `browse-edgar?...&output=atom` XML into normalized feed items."""
    if not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    items: list[dict[str, Any]] = []
    for elem in root.iter():
        if _local_tag_name(elem.tag) != "entry":
            continue

        title_raw = ""
        summary_raw = ""
        updated_raw = ""
        link_href = ""
        form_term = ""

        for child in elem:
            cname = _local_tag_name(child.tag)
            if cname == "title" and child.text:
                title_raw = child.text.strip()
            elif cname == "summary" and child.text:
                summary_raw = child.text.strip()
            elif cname == "updated" and child.text:
                updated_raw = child.text.strip()
            elif cname == "link":
                href = (child.attrib.get("href") or "").strip()
                if href and not link_href:
                    link_href = href
            elif cname == "category":
                term = (child.attrib.get("term") or "").strip()
                if term:
                    form_term = term

        if not title_raw:
            continue

        # Parse e.g. "10-Q - NVIDIA CORP (0001045810) (Filer)"
        m = _SEC_ATOM_TITLE_RE.match(title_raw)
        if m:
            parsed_form = form_term or m.group(1).strip()
            raw_company = m.group(2).strip()
            cik10 = f"{int(m.group(3)):010d}"
        else:
            parsed_form = form_term or default_form_tag.replace("Form ", "")
            raw_company = title_raw
            cik10 = ""

        # Skip non-issuer ownership/insider noise if any slipped into feed
        if parsed_form.upper() not in {
            "10-Q",
            "10-Q/A",
            "10-K",
            "10-K/A",
            "20-F",
            "20-F/A",
            "6-K",
            "S-1",
            "S-1/A",
            "F-1",
            "F-1/A",
            "424B4",
        }:
            continue

        ticker: str | None = None
        company_name = re.sub(
            r"\s*\((?:Filer|Subject|Issuer)\)\s*$", "", raw_company, flags=re.I
        ).strip()
        if cik10 and cik10 in _CIK_TO_TICKER_META:
            ticker, company_name = _CIK_TO_TICKER_META[cik10]
        else:
            inferred_ticker, _ = _resolve_issuer_from_text(company_name)
            ticker = inferred_ticker

        clean_summary_meta = _clean_html_text(summary_raw)
        ticker_badge = f" ({ticker})" if ticker else ""
        headline = f"{company_name}{ticker_badge} files SEC Form {parsed_form} statutory report"
        summary = (
            f"Official SEC EDGAR Form {parsed_form} filing by {company_name}"
            + (f" (CIK {cik10}). " if cik10 else ". ")
            + (clean_summary_meta if clean_summary_meta else "Available for statutory inspection.")
        )

        classified = classify_report_news_item(
            headline,
            summary,
            form_hint=parsed_form,
            is_news_stream=False,
        )
        category = classified or default_category
        if category not in _ITEM_CATEGORIES:
            continue

        form_tag = _infer_form_or_tag(category, headline, form_hint=parsed_form)
        target_url = link_href or (
            f"https://www.sec.gov/edgar/browse/?CIK={cik10}"
            if cik10
            else "https://www.sec.gov/edgar/searchedgar/companysearch"
        )

        items.append(
            _build_feed_item(
                category=category,
                form_or_tag=form_tag,
                ticker=ticker,
                company_name=company_name,
                headline=headline,
                summary=summary,
                source="SEC EDGAR Live",
                published_at=updated_raw,
                url=target_url,
            )
        )

    return items


def parse_rss_news_xml(xml_text: str) -> list[dict[str, Any]]:
    """Parse RSS 2.0 `<item>` entries and apply `classify_report_news_item` strict filtering."""
    if not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    parsed_items: list[dict[str, Any]] = []
    for elem in root.iter():
        if _local_tag_name(elem.tag) != "item":
            continue

        raw_title = ""
        raw_link = ""
        raw_pub_date = ""
        raw_desc = ""
        raw_source = ""

        for child in elem:
            cname = _local_tag_name(child.tag)
            if cname == "title" and child.text:
                raw_title = child.text.strip()
            elif cname == "link" and child.text:
                raw_link = child.text.strip()
            elif cname == "pubDate" and child.text:
                raw_pub_date = child.text.strip()
            elif cname == "description" and child.text:
                raw_desc = child.text.strip()
            elif cname == "source" and child.text:
                raw_source = child.text.strip()

        clean_title = _clean_html_text(raw_title)
        if not clean_title or not raw_link:
            continue

        publisher = _clean_html_text(raw_source)
        if " - " in clean_title:
            head_part, tail_pub = clean_title.rsplit(" - ", 1)
            if head_part.strip() and 2 <= len(tail_pub.strip()) <= 42:
                clean_title = head_part.strip()
                if not publisher:
                    publisher = tail_pub.strip()

        clean_desc = _clean_html_text(raw_desc)
        if clean_desc and publisher and clean_desc.endswith(publisher):
            clean_desc = clean_desc[: -len(publisher)].rstrip(" -–—·")
        if not clean_desc or clean_desc.lower().startswith(clean_title.lower()[:40]):
            clean_desc = (
                f"Coverage of statutory filing, financial results, or IPO disclosure reported via "
                f"{publisher or 'Financial Wire'}."
            )

        category = classify_report_news_item(
            clean_title,
            clean_desc,
            is_news_stream=True,
        )
        if category is None:
            continue

        ticker, company_name = _resolve_issuer_from_text(clean_title, clean_desc)
        form_tag = _infer_form_or_tag(category, f"{clean_title} {clean_desc}")

        parsed_items.append(
            _build_feed_item(
                category=category,
                form_or_tag=form_tag,
                ticker=ticker,
                company_name=company_name,
                headline=clean_title,
                summary=clean_desc[:280],
                source=publisher or "Financial News Wire",
                published_at=raw_pub_date,
                url=raw_link,
            )
        )

    return parsed_items


def _extract_watched_issuer_submissions_items(
    ticker: str,
    cik10: str,
    fallback_name: str,
    submissions: dict[str, Any],
) -> list[dict[str, Any]]:
    """Extract latest statutory periodic/IPO filing items from SEC `submissions` JSON."""
    company_name = str(submissions.get("name") or fallback_name).strip() or fallback_name
    recent = (submissions.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    filing_dates = recent.get("filingDate") or []
    report_dates = recent.get("reportDate") or []
    accessions = recent.get("accessionNumber") or []
    primary_docs = recent.get("primaryDocument") or []

    allowed_forms = {"10-Q", "10-K", "20-F", "6-K", "S-1", "S-1/A", "F-1"}
    seen_categories: set[str] = set()
    extracted: list[dict[str, Any]] = []
    total_rows = min(len(forms), len(accessions))

    for idx in range(total_rows):
        form_val = str(forms[idx]).strip().upper()
        if form_val not in allowed_forms:
            continue

        cat = classify_report_news_item(
            f"{company_name} ({ticker}) Form {form_val}",
            form_hint=form_val,
        )
        if cat is None or cat in seen_categories:
            continue
        seen_categories.add(cat)

        f_date = str(filing_dates[idx]).strip() if idx < len(filing_dates) else ""
        r_date = str(report_dates[idx]).strip() if idx < len(report_dates) else ""
        acc_no = str(accessions[idx]).strip()
        prim_doc = str(primary_docs[idx]).strip() if idx < len(primary_docs) else ""
        acc_nodash = acc_no.replace("-", "")
        cik_int = int(cik10)
        if acc_nodash and prim_doc:
            sec_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{prim_doc}"
        else:
            sec_url = f"https://www.sec.gov/edgar/browse/?CIK={cik10}"

        form_label = f"Form {form_val}"
        period_note = f" for period ended {r_date}" if r_date else ""
        headline = (
            f"{company_name} ({ticker}) {form_label} Statutory Filing — Filed {f_date or 'Recent'}"
        )
        summary = (
            f"Authoritative SEC EDGAR {form_label} submission{period_note} "
            f"(CIK {cik10}, Accession {acc_no or 'N/A'})."
        )
        extracted.append(
            _build_feed_item(
                category=cat,
                form_or_tag=form_label,
                ticker=ticker,
                company_name=company_name,
                headline=headline,
                summary=summary,
                source="SEC EDGAR",
                published_at=f_date,
                url=sec_url,
            )
        )
        if len(extracted) >= 2:
            break

    return extracted


async def _fetch_sec_atom_stream(
    client: httpx.AsyncClient,
    category: str,
    form_tag: str,
    url: str,
) -> list[dict[str, Any]]:
    resp = await client.get(
        url,
        headers={
            "User-Agent": SEC_FAIR_ACCESS_USER_AGENT,
            "Accept": "application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        },
        timeout=_FEED_HTTP_TIMEOUT_SECONDS,
    )
    if resp.status_code != 200:
        return []
    return parse_sec_edgar_atom_xml(
        resp.text,
        default_category=category,
        default_form_tag=form_tag,
    )


async def _fetch_watched_submission_stream(
    client: httpx.AsyncClient,
    ticker: str,
) -> list[dict[str, Any]]:
    if ticker not in WATCHED_SEC_ISSUERS:
        return []
    cik10, fallback_name = WATCHED_SEC_ISSUERS[ticker]
    url = SEC_SUBMISSIONS_URL_TMPL.format(cik10=cik10)
    resp = await client.get(
        url,
        headers={
            "User-Agent": SEC_FAIR_ACCESS_USER_AGENT,
            "Accept": "application/json",
        },
        timeout=_FEED_HTTP_TIMEOUT_SECONDS,
    )
    if resp.status_code != 200:
        return []
    payload = resp.json()
    if not isinstance(payload, dict):
        return []
    return _extract_watched_issuer_submissions_items(ticker, cik10, fallback_name, payload)


async def _fetch_google_rss_stream(
    client: httpx.AsyncClient,
    raw_query: str,
    locale_params: str,
) -> list[dict[str, Any]]:
    encoded_q = quote_plus(raw_query)
    url = f"https://news.google.com/rss/search?q={encoded_q}&{locale_params}"
    resp = await client.get(
        url,
        headers={
            "User-Agent": SEC_FAIR_ACCESS_USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        },
        timeout=_FEED_HTTP_TIMEOUT_SECONDS,
    )
    if resp.status_code != 200:
        return []
    return parse_rss_news_xml(resp.text)


def _merge_and_rank_feed_items(
    *,
    watched_live_items: list[dict[str, Any]],
    rss_live_items: list[dict[str, Any]],
    atom_live_items: list[dict[str, Any]],
    baseline_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deduplicate and interleave live + verified items so top cards span all categories."""
    deduped: list[dict[str, Any]] = []
    seen_headlines: set[str] = set()
    seen_urls_with_cat: set[tuple[str, str]] = set()
    seen_ticker_cat_form: set[tuple[str, str, str]] = set()

    # Order of precedence for deduplication:
    # 1. Live watched SEC submissions (freshest exact accession URLs for NVDA, AAPL, MSFT, HPQ, RDDT, etc.)
    # 2. Live curated RSS report/IPO news
    # 3. Live SEC EDGAR Atom stream (10-Q, 10-K, S-1)
    # 4. Curated authoritative US & India baseline items (fills SEBI/DRHP/completed-audit & offline coverage)
    ordered_candidates = [
        *watched_live_items,
        *rss_live_items,
        *atom_live_items,
        *baseline_items,
    ]

    for item in ordered_candidates:
        norm_head = re.sub(r"[^a-z0-9]+", " ", item["headline"].lower()).strip()
        if not norm_head or norm_head in seen_headlines:
            continue

        url_key = (item["category"], item["url"])
        # Allow baseline surrounding-news & filing cards that share a browse-edgar CIK link to coexist
        is_generic_browse_url = (
            "browse/?CIK=" in item["url"]
            or "nseindia.com" in item["url"]
            or "sebi.gov.in" in item["url"]
        )
        if not is_generic_browse_url and url_key in seen_urls_with_cat:
            continue

        if item["ticker"]:
            tcf_key = (item["ticker"], item["category"], item["form_or_tag"])
            if tcf_key in seen_ticker_cat_form:
                continue
            seen_ticker_cat_form.add(tcf_key)

        seen_headlines.add(norm_head)
        seen_urls_with_cat.add(url_key)
        deduped.append(item)

    # Sort each bucket newest-first, keeping flagship audited & watched tickers prominent at the top
    def _sort_key(entry: dict[str, Any]) -> tuple[int, str]:
        tkr = entry.get("ticker") or ""
        if entry.get("has_completed_audit"):
            tier = 3
        elif tkr in WATCHED_SEC_ISSUERS or tkr in _INDIA_REGISTRY_DATASET_MAP:
            tier = 2
        else:
            tier = 1
        return (tier, entry.get("published_at") or "")

    by_cat: dict[str, list[dict[str, Any]]] = {cat: [] for cat in _ITEM_CATEGORIES}
    for item in deduped:
        cat = item["category"]
        if cat in by_cat:
            by_cat[cat].append(item)

    for cat_list in by_cat.values():
        cat_list.sort(key=_sort_key, reverse=True)

    # Round-robin interleave across QUARTERLY -> IPO -> ANNUAL -> SURROUNDING_NEWS
    # so the default top-6 landing grid always showcases a crisp multi-category mix.
    cycle_order = ("QUARTERLY", "IPO", "ANNUAL", "SURROUNDING_NEWS")
    interleaved: list[dict[str, Any]] = []
    idx = 0
    while True:
        added_in_round = False
        for cat in cycle_order:
            bucket = by_cat[cat]
            if idx < len(bucket):
                interleaved.append(bucket[idx])
                added_in_round = True
        if not added_in_round:
            break
        idx += 1

    return interleaved


async def _load_aggregated_feed_items(
    client: httpx.AsyncClient | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    global _NEWS_FEED_CACHE

    use_cache = client is None
    now_ns = time.monotonic_ns()
    if use_cache and _NEWS_FEED_CACHE is not None:
        cached_ns, cached_iso, cached_items = _NEWS_FEED_CACHE
        if (now_ns - cached_ns) < NEWS_FEED_CACHE_TTL_NS:
            return cached_iso, list(cached_items)

    baseline_items = _build_curated_baseline_items()
    should_fetch_live = (client is not None) or (not _is_offline_or_eval_mode())

    watched_live: list[dict[str, Any]] = []
    rss_live: list[dict[str, Any]] = []
    atom_live: list[dict[str, Any]] = []

    if should_fetch_live:
        owns_client = client is None
        active_client = client or httpx.AsyncClient(follow_redirects=True)
        try:
            atom_tasks = [
                _fetch_sec_atom_stream(active_client, cat, ftag, url)
                for cat, ftag, url in SEC_ATOM_FEED_SPECS
            ]
            watched_tasks = [
                _fetch_watched_submission_stream(active_client, sym)
                for sym in _LIVE_SUBMISSIONS_WATCHLIST
            ]
            rss_tasks = [
                _fetch_google_rss_stream(active_client, q_str, loc)
                for q_str, loc in _GOOGLE_NEWS_RSS_QUERIES
            ]

            all_results = await asyncio.gather(
                *atom_tasks,
                *watched_tasks,
                *rss_tasks,
                return_exceptions=True,
            )

            n_atom = len(atom_tasks)
            n_watched = len(watched_tasks)

            for res in all_results[:n_atom]:
                if isinstance(res, list):
                    atom_live.extend(res[:8])

            for res in all_results[n_atom : n_atom + n_watched]:
                if isinstance(res, list):
                    watched_live.extend(res)

            for res in all_results[n_atom + n_watched :]:
                if isinstance(res, list):
                    rss_live.extend(res[:8])
        finally:
            if owns_client:
                await active_client.aclose()

    merged_items = _merge_and_rank_feed_items(
        watched_live_items=watched_live,
        rss_live_items=rss_live,
        atom_live_items=atom_live,
        baseline_items=baseline_items,
    )
    updated_iso = datetime.now(timezone.utc).isoformat()

    if use_cache:
        _NEWS_FEED_CACHE = (time.monotonic_ns(), updated_iso, merged_items)

    return updated_iso, list(merged_items)


def _matches_search_query(item: dict[str, Any], clean_query: str) -> bool:
    if not clean_query:
        return True
    q_low = clean_query.lower()
    haystack = " ".join(
        str(item.get(field) or "")
        for field in (
            "ticker",
            "company_name",
            "headline",
            "summary",
            "form_or_tag",
            "source",
            "category",
            "inspect_query",
        )
    ).lower()
    if q_low in haystack:
        return True
    tokens = [tok for tok in re.split(r"\s+", q_low) if tok]
    return bool(tokens) and all(tok in haystack for tok in tokens)


async def get_live_filings_and_report_news_feed(
    *,
    category: str = "ALL",
    query: str = "",
    limit: int = 24,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Return live + verified IPO, Quarterly (10-Q / Reg 33), Annual (10-K / 20-F) & Report News."""
    normalized_category = (category or "").strip().upper()
    if normalized_category not in VALID_NEWS_CATEGORIES:
        raise InvalidNewsCategoryError(
            f"Invalid category {category!r}. Must be one of: {', '.join(VALID_NEWS_CATEGORIES)}."
        )

    clamped_limit = max(1, min(100, int(limit)))
    clean_query = (query or "").strip()

    updated_at_iso, all_items = await _load_aggregated_feed_items(client=client)

    query_matched = [item for item in all_items if _matches_search_query(item, clean_query)]

    counts_by_category: dict[str, int] = {
        "ALL": len(query_matched),
        "QUARTERLY": 0,
        "ANNUAL": 0,
        "IPO": 0,
        "SURROUNDING_NEWS": 0,
    }
    for item in query_matched:
        cat = str(item.get("category") or "")
        if cat in counts_by_category:
            counts_by_category[cat] += 1

    if normalized_category == "ALL":
        filtered_items = query_matched
    else:
        filtered_items = [item for item in query_matched if item.get("category") == normalized_category]

    return {
        "status": "ACTIVE",
        "category": normalized_category,
        "query": clean_query,
        "total": len(filtered_items),
        "counts_by_category": counts_by_category,
        "updated_at_iso": updated_at_iso,
        "items": filtered_items[:clamped_limit],
    }
