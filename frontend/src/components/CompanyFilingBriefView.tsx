import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  ArrowUpRight,
  Building2,
  CheckCircle2,
  Download,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Newspaper,
  RefreshCw,
  ShieldCheck,
  Volume2,
} from 'lucide-react';
import { fetchCompanyFilingBrief } from '../hooks/useAuditPipeline';
import { resolveApiBaseUrl } from '../lib/firebase';
import {
  formatDecimalDisplay,
  formatUnitDisplay,
  type CompanyFilingBrief,
  type CompanyFilingMetricItem,
  type DatasetKey,
} from '../types/vericall';

export interface CompanyFilingBriefViewProps {
  queryOrTicker: string;
  onBackToFeed: () => void;
  onOpenCompletedAudit?: (datasetKey: DatasetKey, auditId?: string | null) => void;
  onStartAuditWithFiling: (prefill: {
    companyName: string;
    ticker: string;
    datasetKey: DatasetKey;
    fiscalPeriod: string;
    source: 'VERIFIED_BUNDLE' | 'SEC_EDGAR_LIVE';
  }) => void;
  onAutoAnalyzeCompany?: (queryOrTicker: string) => void;
  isAutoAnalyzing?: boolean;
}

const VERIFIED_BUNDLE_TICKERS = new Set([
  'HPQ',
  'INFY',
  'FRACTAL',
  'LSCC',
  'DIXON',
  'ATHER',
]);

function resolveDownloadHref(apiBase: string, rawUrl: string): string {
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    return '#';
  }
  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }
  const normalized = trimmed.startsWith('/') ? trimmed : `/${trimmed}`;
  return `${apiBase}${normalized}`;
}

function formatFormBadgeLabel(rawForm: string): string {
  const trimmed = (rawForm || '').trim();
  if (!trimmed) {
    return 'Official Filing';
  }
  const upper = trimmed.toUpperCase();
  if (
    upper.startsWith('FORM ') ||
    upper.startsWith('SEBI') ||
    upper.startsWith('IPO ')
  ) {
    return trimmed;
  }
  if (upper === 'DRHP' || upper === 'RHP') {
    return `IPO ${upper}`;
  }
  if (
    /^(10-Q|10-K|20-F|6-K|8-K|S-1|F-1|424B4)(\/A)?$/i.test(trimmed)
  ) {
    return `Form ${upper}`;
  }
  return trimmed;
}

function isRateOrMarginUnit(rawUnit?: string | null): boolean {
  const upper = (rawUnit || '').trim().toUpperCase();
  return (
    upper === 'PCT' ||
    upper === 'PERCENT' ||
    upper === '%' ||
    upper.startsWith('%') ||
    upper === 'BPS'
  );
}

export function formatHumanFilingNumber(
  rawValue: string | number | null | undefined,
  rawUnit?: string | null,
): string {
  if (rawValue === null || rawValue === undefined || rawValue === '') {
    return '—';
  }
  const cleaned = String(rawValue).replace(/,/g, '').trim();
  const numeric = Number.parseFloat(cleaned);
  if (!Number.isFinite(numeric)) {
    return String(rawValue);
  }

  const unitUpper = (rawUnit || '').trim().toUpperCase();
  const sign = numeric < 0 ? '-' : '';
  const abs = Math.abs(numeric);

  if (
    unitUpper === 'PCT' ||
    unitUpper === 'PERCENT' ||
    unitUpper === '%' ||
    unitUpper.startsWith('%')
  ) {
    return `${numeric.toFixed(2)}%`;
  }

  if (unitUpper === 'BPS') {
    return `${Math.round(numeric)} bps`;
  }

  if (unitUpper === 'USD' || unitUpper === 'US$' || unitUpper === '$') {
    if (abs >= 1_000_000_000_000) {
      return `${sign}$${(abs / 1_000_000_000_000).toFixed(2)}T`;
    }
    if (abs >= 1_000_000_000) {
      return `${sign}$${(abs / 1_000_000_000).toFixed(2)}B`;
    }
    if (abs >= 1_000_000) {
      return `${sign}$${(abs / 1_000_000).toFixed(2)}M`;
    }
    if (abs >= 1_000) {
      return `${sign}$${(abs / 1_000).toFixed(2)}K`;
    }
    return `${sign}$${abs.toFixed(2)}`;
  }

  if (
    unitUpper === 'USD_MILLIONS' ||
    unitUpper === '$M' ||
    unitUpper === '$ IN MILLIONS'
  ) {
    if (abs >= 1_000) {
      return `${sign}$${(abs / 1_000).toFixed(2)}B`;
    }
    return `${sign}$${abs.toFixed(2)}M`;
  }

  if (unitUpper === 'USD_BILLIONS' || unitUpper === '$B') {
    return `${sign}$${abs.toFixed(2)}B`;
  }

  if (
    unitUpper === 'INR_CRORES' ||
    unitUpper === 'INR CRORES' ||
    unitUpper === '₹ CRORES'
  ) {
    return `${sign}₹${abs.toLocaleString('en-IN', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })} Cr`;
  }

  if (
    unitUpper === 'INR_LAKHS' ||
    unitUpper === 'INR LAKHS' ||
    unitUpper === '₹ LAKHS'
  ) {
    return `${sign}₹${abs.toLocaleString('en-IN', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })} L`;
  }

  if (unitUpper === 'DAYS') {
    return `${numeric.toFixed(1)} Days`;
  }

  if (unitUpper === 'SHARES') {
    if (abs >= 1_000_000_000) {
      return `${sign}${(abs / 1_000_000_000).toFixed(2)}B sh`;
    }
    if (abs >= 1_000_000) {
      return `${sign}${(abs / 1_000_000).toFixed(2)}M sh`;
    }
    return `${sign}${Math.round(abs).toLocaleString('en-US')} sh`;
  }

  const formatted = formatDecimalDisplay(cleaned);
  const unitLabel = formatUnitDisplay(rawUnit);
  return unitLabel ? `${formatted} ${unitLabel}` : formatted;
}

function formatMetricDeltaBadge(metric: CompanyFilingMetricItem): {
  text: string;
  tone: 'positive' | 'negative' | 'neutral';
} {
  if (isRateOrMarginUnit(metric.unit)) {
    const bps = Number.isFinite(metric.delta_bps) ? Math.round(metric.delta_bps) : 0;
    const prefix = bps > 0 ? '+' : '';
    return {
      text: `${prefix}${bps} bps YoY`,
      tone: bps > 0 ? 'positive' : bps < 0 ? 'negative' : 'neutral',
    };
  }

  const pct = Number.parseFloat(String(metric.delta_pct || '0').replace(/,/g, ''));
  if (!Number.isFinite(pct)) {
    return { text: '0.0% YoY', tone: 'neutral' };
  }
  const prefix = pct > 0 ? '+' : '';
  const trimmedFixed = pct.toFixed(2).replace(/(\.\d)0$/, '$1');
  return {
    text: `${prefix}${trimmedFixed}% YoY`,
    tone: pct > 0 ? 'positive' : pct < 0 ? 'negative' : 'neutral',
  };
}

function getCategoryPillPalette(categoryRaw: string): {
  bg: string;
  text: string;
  border: string;
  label: string;
} {
  const upper = (categoryRaw || '').trim().toUpperCase();
  if (upper === 'IPO') {
    return {
      bg: 'var(--sev-high-bg)',
      text: 'var(--sev-high-text)',
      border: 'var(--sev-high-border)',
      label: 'IPO FILING',
    };
  }
  if (upper === 'ANNUAL') {
    return {
      bg: 'var(--verified-bg)',
      text: 'var(--verified-text)',
      border: 'var(--verified-border)',
      label: 'ANNUAL REPORT',
    };
  }
  if (upper === 'QUARTERLY') {
    return {
      bg: 'var(--sev-medium-bg)',
      text: 'var(--sev-medium-text)',
      border: 'var(--sev-medium-border)',
      label: 'QUARTERLY',
    };
  }
  if (upper === 'EARNINGS_RELEASE') {
    return {
      bg: 'var(--surface-2)',
      text: 'var(--ink-secondary)',
      border: 'var(--border-2)',
      label: 'EARNINGS 8-K',
    };
  }
  return {
    bg: 'var(--surface-2)',
    text: 'var(--ink-secondary)',
    border: 'var(--border-2)',
    label: upper ? upper.replace(/_/g, ' ') : 'REPORT BRIEF',
  };
}

export const CompanyFilingBriefView: React.FC<CompanyFilingBriefViewProps> = ({
  queryOrTicker,
  onBackToFeed,
  onOpenCompletedAudit,
  onStartAuditWithFiling,
  onAutoAnalyzeCompany,
  isAutoAnalyzing = false,
}) => {
  const [brief, setBrief] = useState<CompanyFilingBrief | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState<number>(0);

  const apiBase = useMemo(() => resolveApiBaseUrl(), []);

  useEffect(() => {
    let cancelled = false;
    setIsLoading(true);
    setErrorMessage(null);

    (async () => {
      try {
        const result = await fetchCompanyFilingBrief(queryOrTicker);
        if (!cancelled) {
          setBrief(result);
          setIsLoading(false);
        }
      } catch (err) {
        if (!cancelled) {
          setBrief(null);
          setErrorMessage(
            (err as Error).message ||
              `Could not find an official filing match for "${queryOrTicker}".`,
          );
          setIsLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [queryOrTicker, reloadNonce]);

  const handleRetry = useCallback(() => {
    setReloadNonce((n) => n + 1);
  }, []);

  const handleStartAudit = useCallback(() => {
    if (!brief) {
      return;
    }
    const isVerifiedBundle =
      brief.latest_filing.pdf_download_url.includes('verified:') ||
      VERIFIED_BUNDLE_TICKERS.has(brief.ticker.toUpperCase());
    onStartAuditWithFiling({
      companyName: brief.company_name,
      ticker: brief.ticker,
      datasetKey: brief.dataset_key,
      fiscalPeriod:
        brief.latest_filing.fiscal_period ||
        `${brief.latest_filing.form} (${brief.latest_filing.report_date || brief.latest_filing.filing_date})`,
      source: isVerifiedBundle ? 'VERIFIED_BUNDLE' : 'SEC_EDGAR_LIVE',
    });
  }, [brief, onStartAuditWithFiling]);

  const handleAutoAnalyze = useCallback(() => {
    if (!onAutoAnalyzeCompany) {
      handleStartAudit();
      return;
    }
    const target = (brief?.ticker || queryOrTicker || '').trim();
    if (!target) {
      return;
    }
    onAutoAnalyzeCompany(target);
  }, [brief, handleStartAudit, onAutoAnalyzeCompany, queryOrTicker]);

  const metricEntries = useMemo(() => {
    if (!brief?.key_metrics) {
      return [];
    }
    return Object.entries(brief.key_metrics).filter(
      ([, item]) => Boolean(item && item.current_value !== undefined && item.current_value !== ''),
    );
  }, [brief]);

  const resolvedPdfHref = useMemo(() => {
    if (!brief) {
      return '#';
    }
    return resolveDownloadHref(apiBase, brief.latest_filing.pdf_download_url);
  }, [apiBase, brief]);

  const resolvedAudioHref = useMemo(() => {
    if (!brief?.latest_filing.audio_download_url) {
      return null;
    }
    return resolveDownloadHref(apiBase, brief.latest_filing.audio_download_url);
  }, [apiBase, brief]);

  return (
    <section
      data-testid="company-filing-brief-view"
      aria-label="Company Latest Filing Brief"
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: '18px',
        marginTop: '14px',
        animation: 'e2PanelGlide 220ms var(--ease-out-expo)',
      }}
    >
      {/* Top Navigation & Audit Action Bar */}
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '10px',
        }}
      >
        <button
          type="button"
          data-testid="brief-back-to-feed"
          onClick={onBackToFeed}
          className="btn-editorial"
        >
          <span>← Back to Search &amp; Live Feed</span>
        </button>

        {brief && !isLoading && (
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              gap: '8px',
            }}
          >
            {brief.has_completed_audit && (
              <button
                type="button"
                data-testid="brief-open-audit-btn"
                onClick={() =>
                  onOpenCompletedAudit?.(brief.dataset_key, brief.completed_audit_id)
                }
                className="btn-editorial"
                style={{
                  borderColor: 'var(--verified-border)',
                  backgroundColor: 'var(--verified-bg)',
                  color: 'var(--verified-text)',
                  fontWeight: 600,
                }}
              >
                <CheckCircle2 size={14} aria-hidden="true" />
                <span>Open Full Call Audit →</span>
              </button>
            )}

            {onAutoAnalyzeCompany && (
              <button
                type="button"
                data-testid="brief-top-auto-analyze-btn"
                onClick={handleAutoAnalyze}
                disabled={isAutoAnalyzing}
                className="btn-editorial btn-editorial-primary ev2-auto-analyze-cta"
                title="Automatically download PDF + call audio clip and run analysis"
              >
                {isAutoAnalyzing ? (
                  <>
                    <span className="e2-spinner" aria-hidden="true" />
                    <span>Downloading Audio + PDF…</span>
                  </>
                ) : (
                  <>
                    <Download size={14} aria-hidden="true" />
                    <span>Download Audio + PDF &amp; Analyze</span>
                  </>
                )}
              </button>
            )}

            <button
              type="button"
              data-testid="brief-start-audit-btn"
              onClick={handleStartAudit}
              className={
                onAutoAnalyzeCompany
                  ? 'btn-editorial'
                  : 'btn-editorial btn-editorial-primary'
              }
            >
              <ShieldCheck size={14} aria-hidden="true" />
              <span>
                {onAutoAnalyzeCompany
                  ? 'Custom Upload / Options'
                  : 'Audit Call Audio vs. This Filing'}
              </span>
            </button>
          </div>
        )}
      </div>

      {/* Loading State */}
      {isLoading && (
        <div
          role="status"
          aria-live="polite"
          style={{
            background: 'var(--surface-elevated)',
            border: '1px solid var(--border-1)',
            borderRadius: '12px',
            padding: '28px 24px',
            boxShadow: 'var(--card-shadow)',
            display: 'flex',
            flexDirection: 'column',
            gap: '14px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span className="e2-spinner" aria-hidden="true" />
            <span
              style={{
                fontSize: '14px',
                fontWeight: 600,
                color: 'var(--ink-primary)',
              }}
            >
              Retrieving latest official regulatory filing &amp; key figures for{' '}
              <span className="tabular-mono">{queryOrTicker}</span>…
            </span>
          </div>
          <p
            style={{
              margin: 0,
              fontSize: '13px',
              color: 'var(--ink-secondary)',
            }}
          >
            Pulling most recent periodic submission, comparable period financial lines,
            filing history, and report coverage.
          </p>
        </div>
      )}

      {/* Error / Company Not Found State */}
      {!isLoading && errorMessage && (
        <div
          role="alert"
          style={{
            background: 'var(--surface-elevated)',
            border: '1px solid var(--border-1)',
            borderRadius: '12px',
            padding: '26px 24px',
            boxShadow: 'var(--card-shadow)',
            display: 'flex',
            flexDirection: 'column',
            gap: '14px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: '12px' }}>
            <div
              style={{
                width: '36px',
                height: '36px',
                borderRadius: '8px',
                backgroundColor: 'var(--sev-critical-bg)',
                border: '1px solid var(--sev-critical-border)',
                color: 'var(--sev-critical-text)',
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                flexShrink: 0,
              }}
            >
              <AlertCircle size={18} aria-hidden="true" />
            </div>
            <div style={{ minWidth: 0 }}>
              <h2
                style={{
                  margin: 0,
                  fontSize: '16px',
                  fontWeight: 700,
                  color: 'var(--ink-primary)',
                }}
              >
                We could not match &ldquo;{queryOrTicker}&rdquo; to a regulatory filing
              </h2>
              <p
                style={{
                  margin: '6px 0 0',
                  fontSize: '13.5px',
                  color: 'var(--ink-secondary)',
                  lineHeight: 1.55,
                }}
              >
                {errorMessage} Try searching by official stock ticker (such as{' '}
                <span className="tabular-mono">NVDA</span>,{' '}
                <span className="tabular-mono">AAPL</span>,{' '}
                <span className="tabular-mono">MSFT</span>,{' '}
                <span className="tabular-mono">INFY</span>) or full legal issuer name.
              </p>
            </div>
          </div>

          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              gap: '10px',
            }}
          >
            <button
              type="button"
              onClick={handleRetry}
              className="btn-editorial btn-editorial-primary"
            >
              <RefreshCw size={13} aria-hidden="true" />
              <span>Retry Lookup</span>
            </button>
            <button
              type="button"
              onClick={onBackToFeed}
              className="btn-editorial"
            >
              <ArrowLeft size={13} aria-hidden="true" />
              <span>Back to Search &amp; Live Feed</span>
            </button>
          </div>
        </div>
      )}

      {/* Loaded Brief Content */}
      {!isLoading && brief && (
        <>
          {/* 1. Most Recent Filing Hero Card */}
          <article
            style={{
              background: 'var(--surface-elevated)',
              border: '1px solid var(--border-1)',
              borderRadius: '12px',
              padding: '22px 24px',
              boxShadow: 'var(--card-shadow)',
              display: 'flex',
              flexDirection: 'column',
              gap: '16px',
            }}
          >
            {/* Top Metadata Pills */}
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '10px',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  alignItems: 'center',
                  gap: '8px',
                }}
              >
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '5px',
                    padding: '3px 9px',
                    borderRadius: '6px',
                    fontSize: '11.5px',
                    fontWeight: 700,
                    backgroundColor: 'var(--sev-medium-bg)',
                    color: 'var(--sev-medium-text)',
                    border: '1px solid var(--sev-medium-border)',
                  }}
                >
                  <FileText size={12} aria-hidden="true" />
                  <span>{formatFormBadgeLabel(brief.latest_filing.form)}</span>
                </span>

                <span
                  className="tabular-mono"
                  style={{
                    padding: '3px 8px',
                    borderRadius: '6px',
                    fontSize: '11.5px',
                    fontWeight: 700,
                    backgroundColor: 'var(--surface-2)',
                    color: 'var(--ink-primary)',
                    border: '1px solid var(--border-2)',
                  }}
                >
                  {brief.ticker}
                </span>

                <span
                  className="tabular-mono"
                  style={{
                    padding: '3px 8px',
                    borderRadius: '6px',
                    fontSize: '11.5px',
                    backgroundColor: 'var(--surface-2)',
                    color: 'var(--ink-secondary)',
                    border: '1px solid var(--border-1)',
                  }}
                >
                  {brief.identifier}
                </span>

                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '5px',
                    fontSize: '12px',
                    color: 'var(--ink-muted)',
                  }}
                >
                  <Building2 size={12} aria-hidden="true" />
                  <span>{brief.jurisdiction}</span>
                </span>
              </div>

              {brief.has_completed_audit && (
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '5px',
                    padding: '3px 9px',
                    borderRadius: '999px',
                    fontSize: '11px',
                    fontWeight: 600,
                    backgroundColor: 'var(--verified-bg)',
                    color: 'var(--verified-text)',
                    border: '1px solid var(--verified-border)',
                  }}
                >
                  <CheckCircle2 size={12} aria-hidden="true" />
                  <span>Call vs. Filing Audit Ready</span>
                </span>
              )}
            </div>

            {/* Company Title + Plain-English Filing Summary */}
            <div style={{ minWidth: 0 }}>
              <h1
                style={{
                  margin: 0,
                  fontSize: 'clamp(20px, 2.4vw, 26px)',
                  fontWeight: 700,
                  letterSpacing: '-0.02em',
                  color: 'var(--ink-primary)',
                  lineHeight: 1.25,
                }}
              >
                {brief.company_name}
              </h1>
              <p
                style={{
                  margin: '6px 0 0',
                  fontSize: '14px',
                  color: 'var(--ink-secondary)',
                  lineHeight: 1.5,
                }}
              >
                Most recent official filing submitted{' '}
                <strong className="tabular-mono" style={{ color: 'var(--ink-primary)' }}>
                  {brief.latest_filing.filing_date || 'Recently'}
                </strong>{' '}
                · Period ended{' '}
                <strong className="tabular-mono" style={{ color: 'var(--ink-primary)' }}>
                  {brief.latest_filing.report_date || brief.latest_filing.fiscal_period}
                </strong>
                {brief.latest_filing.fiscal_period &&
                brief.latest_filing.report_date &&
                brief.latest_filing.fiscal_period !== brief.latest_filing.report_date
                  ? ` (${brief.latest_filing.fiscal_period})`
                  : ''}
              </p>
              {brief.latest_filing.accession_number && (
                <div
                  className="tabular-mono"
                  style={{
                    marginTop: '6px',
                    fontSize: '11.5px',
                    color: 'var(--ink-muted)',
                    overflowWrap: 'anywhere',
                  }}
                >
                  Filing Reference: {brief.latest_filing.accession_number}
                </div>
              )}
            </div>

            {/* Direct Download & Official Source Action Buttons */}
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'center',
                gap: '10px',
                paddingTop: '4px',
              }}
            >
              {onAutoAnalyzeCompany && (
                <button
                  type="button"
                  data-testid="brief-auto-analyze-btn"
                  onClick={handleAutoAnalyze}
                  disabled={isAutoAnalyzing}
                  className="btn-editorial btn-editorial-primary ev2-auto-analyze-cta"
                  title="Automatically download PDF + call audio clip and run analysis"
                >
                  {isAutoAnalyzing ? (
                    <>
                      <span className="e2-spinner" aria-hidden="true" />
                      <span>Downloading Audio + PDF…</span>
                    </>
                  ) : (
                    <>
                      <Download size={14} aria-hidden="true" />
                      <span>Download Audio + PDF &amp; Analyze</span>
                    </>
                  )}
                </button>
              )}

              <a
                data-testid="brief-download-pdf"
                href={resolvedPdfHref}
                download={brief.latest_filing.pdf_filename}
                className={
                  onAutoAnalyzeCompany
                    ? 'btn-editorial'
                    : 'btn-editorial btn-editorial-primary'
                }
              >
                <Download size={14} aria-hidden="true" />
                <span>Download Latest Filing PDF</span>
              </a>

              <a
                data-testid="brief-official-source-link"
                href={brief.latest_filing.official_filing_url}
                target="_blank"
                rel="noopener noreferrer"
                className="btn-editorial"
              >
                <span>View Official Filing Source ↗</span>
              </a>

              {resolvedAudioHref && brief.latest_filing.audio_filename && (
                <a
                  href={resolvedAudioHref}
                  download={brief.latest_filing.audio_filename}
                  className="btn-editorial"
                >
                  <Volume2 size={14} aria-hidden="true" />
                  <span>Download Earnings Call Audio</span>
                </a>
              )}
            </div>
          </article>

          {/* 2. Key Numbers in Latest Filing */}
          <section
            aria-label="Key Numbers in Latest Filing"
            style={{
              background: 'var(--surface-elevated)',
              border: '1px solid var(--border-1)',
              borderRadius: '12px',
              padding: '20px 24px',
              boxShadow: 'var(--card-shadow)',
              display: 'flex',
              flexDirection: 'column',
              gap: '16px',
            }}
          >
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'baseline',
                justifyContent: 'space-between',
                gap: '8px',
              }}
            >
              <div>
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    fontSize: '11px',
                    fontWeight: 700,
                    textTransform: 'uppercase',
                    letterSpacing: '0.05em',
                    color: 'var(--ink-muted)',
                  }}
                >
                  <FileSpreadsheet size={13} aria-hidden="true" />
                  <span>Statutory Financial Summary</span>
                </div>
                <h2
                  style={{
                    margin: '3px 0 0',
                    fontSize: '16.5px',
                    fontWeight: 700,
                    color: 'var(--ink-primary)',
                  }}
                >
                  Key Numbers in Latest Filing
                </h2>
              </div>
              <span
                style={{
                  fontSize: '12px',
                  color: 'var(--ink-muted)',
                }}
              >
                Exact figures reported in {formatFormBadgeLabel(brief.latest_filing.form)} vs. prior comparable period
              </span>
            </div>

            {metricEntries.length === 0 ? (
              <p
                style={{
                  margin: 0,
                  padding: '14px 16px',
                  borderRadius: '8px',
                  backgroundColor: 'var(--surface-2)',
                  border: '1px solid var(--border-1)',
                  fontSize: '13px',
                  color: 'var(--ink-secondary)',
                }}
              >
                Structured financial line items were not separately tagged in this submission; open or download the official filing PDF above for complete financial statements.
              </p>
            ) : (
              <>
                {/* Responsive KPI Cards */}
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 205px), 1fr))',
                    gap: '12px',
                  }}
                >
                  {metricEntries.slice(0, 6).map(([key, metric]) => {
                    const delta = formatMetricDeltaBadge(metric);
                    const pillStyles =
                      delta.tone === 'positive'
                        ? {
                            bg: 'var(--verified-bg)',
                            color: 'var(--verified-text)',
                            border: 'var(--verified-border)',
                          }
                        : delta.tone === 'negative'
                          ? {
                              bg: 'var(--sev-critical-bg)',
                              color: 'var(--sev-critical-text)',
                              border: 'var(--sev-critical-border)',
                            }
                          : {
                              bg: 'var(--surface-3)',
                              color: 'var(--ink-secondary)',
                              border: 'var(--border-1)',
                            };

                    return (
                      <div
                        key={key}
                        style={{
                          padding: '14px 16px',
                          borderRadius: '10px',
                          backgroundColor: 'var(--surface-2)',
                          border: '1px solid var(--border-1)',
                          display: 'flex',
                          flexDirection: 'column',
                          justifyContent: 'space-between',
                          gap: '8px',
                          minWidth: 0,
                        }}
                      >
                        <div
                          style={{
                            fontSize: '12px',
                            fontWeight: 600,
                            color: 'var(--ink-secondary)',
                            lineHeight: 1.35,
                          }}
                        >
                          {metric.label}
                        </div>

                        <div
                          className="tabular-mono"
                          style={{
                            fontSize: '21px',
                            fontWeight: 700,
                            letterSpacing: '-0.02em',
                            color: 'var(--ink-primary)',
                            lineHeight: 1.2,
                          }}
                        >
                          {formatHumanFilingNumber(metric.current_value, metric.unit)}
                        </div>

                        <div
                          style={{
                            display: 'flex',
                            flexWrap: 'wrap',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: '6px',
                          }}
                        >
                          <span
                            className="tabular-mono"
                            style={{
                              fontSize: '11.5px',
                              color: 'var(--ink-muted)',
                            }}
                          >
                            Prior: {formatHumanFilingNumber(metric.prior_value, metric.unit)}
                          </span>

                          <span
                            className="tabular-mono"
                            style={{
                              padding: '2px 7px',
                              borderRadius: '999px',
                              fontSize: '11px',
                              fontWeight: 700,
                              backgroundColor: pillStyles.bg,
                              color: pillStyles.color,
                              border: `1px solid ${pillStyles.border}`,
                            }}
                          >
                            {delta.text}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Detailed Statutory Comparison Table */}
                <div style={{ width: '100%', overflowX: 'auto' }}>
                  <table className="ev2-table statutory-table">
                    <thead>
                      <tr>
                        <th>Line Item</th>
                        <th>Latest Period</th>
                        <th>Prior Comparable</th>
                        <th>YoY Change</th>
                      </tr>
                    </thead>
                    <tbody>
                      {metricEntries.map(([key, metric]) => {
                        const delta = formatMetricDeltaBadge(metric);
                        const deltaColor =
                          delta.tone === 'positive'
                            ? 'var(--verified-text)'
                            : delta.tone === 'negative'
                              ? 'var(--sev-critical-text)'
                              : 'var(--ink-secondary)';
                        return (
                          <tr key={key}>
                            <td>
                              <div
                                style={{
                                  fontWeight: 600,
                                  color: 'var(--ink-primary)',
                                }}
                              >
                                {metric.label}
                              </div>
                              {(metric.current_period_end || metric.prior_period_end) && (
                                <div
                                  className="tabular-mono"
                                  style={{
                                    fontSize: '11px',
                                    color: 'var(--ink-muted)',
                                    marginTop: '2px',
                                  }}
                                >
                                  {metric.current_period_end
                                    ? `Ended ${metric.current_period_end}`
                                    : ''}
                                  {metric.current_period_end && metric.prior_period_end
                                    ? ` vs. ${metric.prior_period_end}`
                                    : ''}
                                </div>
                              )}
                            </td>
                            <td className="tabular-mono num" style={{ fontWeight: 700 }}>
                              {formatHumanFilingNumber(metric.current_value, metric.unit)}
                            </td>
                            <td
                              className="tabular-mono num"
                              style={{ color: 'var(--ink-secondary)' }}
                            >
                              {formatHumanFilingNumber(metric.prior_value, metric.unit)}
                            </td>
                            <td
                              className="tabular-mono num"
                              style={{
                                fontWeight: 700,
                                color: deltaColor,
                              }}
                            >
                              {delta.text}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </section>

          {/* 3. Two-Column Bottom Section: Recent Filings History + Surrounding Report News */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 320px), 1fr))',
              gap: '18px',
              alignItems: 'start',
            }}
          >
            {/* Left Column: Recent Official Filings */}
            <section
              aria-label="Recent Official Filings"
              style={{
                background: 'var(--surface-elevated)',
                border: '1px solid var(--border-1)',
                borderRadius: '12px',
                padding: '20px 22px',
                boxShadow: 'var(--card-shadow)',
                display: 'flex',
                flexDirection: 'column',
                gap: '14px',
                minWidth: 0,
              }}
            >
              <div>
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    fontSize: '11px',
                    fontWeight: 700,
                    textTransform: 'uppercase',
                    letterSpacing: '0.05em',
                    color: 'var(--ink-muted)',
                  }}
                >
                  <FileText size={13} aria-hidden="true" />
                  <span>Filing History</span>
                </div>
                <h2
                  style={{
                    margin: '3px 0 0',
                    fontSize: '15.5px',
                    fontWeight: 700,
                    color: 'var(--ink-primary)',
                  }}
                >
                  Recent Official Filings (10-Q · 10-K · S-1 · 8-K)
                </h2>
              </div>

              {brief.recent_filings.length === 0 ? (
                <p
                  style={{
                    margin: 0,
                    fontSize: '13px',
                    color: 'var(--ink-secondary)',
                  }}
                >
                  No prior electronic submissions listed for this issuer.
                </p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                  {brief.recent_filings.map((row, idx) => {
                    const catPalette = getCategoryPillPalette(row.category);
                    return (
                      <div
                        key={`${row.accession_number || row.filing_date}-${idx}`}
                        style={{
                          padding: '12px 14px',
                          borderRadius: '9px',
                          backgroundColor: 'var(--surface-2)',
                          border: '1px solid var(--border-1)',
                          display: 'flex',
                          flexWrap: 'wrap',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: '10px',
                        }}
                      >
                        <div style={{ minWidth: 0, flex: '1 1 200px' }}>
                          <div
                            style={{
                              display: 'flex',
                              flexWrap: 'wrap',
                              alignItems: 'center',
                              gap: '7px',
                            }}
                          >
                            <span
                              style={{
                                fontWeight: 700,
                                fontSize: '13px',
                                color: 'var(--ink-primary)',
                              }}
                            >
                              {formatFormBadgeLabel(row.form)}
                            </span>
                            <span
                              style={{
                                padding: '1.5px 7px',
                                borderRadius: '4px',
                                fontSize: '10.5px',
                                fontWeight: 700,
                                backgroundColor: catPalette.bg,
                                color: catPalette.text,
                                border: `1px solid ${catPalette.border}`,
                              }}
                            >
                              {catPalette.label}
                            </span>
                          </div>
                          <div
                            className="tabular-mono"
                            style={{
                              marginTop: '5px',
                              fontSize: '11.5px',
                              color: 'var(--ink-secondary)',
                            }}
                          >
                            Filed {row.filing_date}
                            {row.report_date ? ` · Period ${row.report_date}` : ''}
                          </div>
                          {row.accession_number && (
                            <div
                              className="tabular-mono"
                              style={{
                                marginTop: '2px',
                                fontSize: '11px',
                                color: 'var(--ink-muted)',
                                overflowWrap: 'anywhere',
                              }}
                            >
                              {row.accession_number}
                            </div>
                          )}
                        </div>

                        <a
                          href={row.official_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="btn-editorial"
                          style={{ height: '30px', padding: '0 10px', fontSize: '11.5px' }}
                        >
                          <span>Source</span>
                          <ExternalLink size={12} aria-hidden="true" />
                        </a>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Right Column: Surrounding IPO, Quarterly & Annual Report News */}
            <section
              aria-label="Surrounding IPO, Quarterly & Annual Report News"
              style={{
                background: 'var(--surface-elevated)',
                border: '1px solid var(--border-1)',
                borderRadius: '12px',
                padding: '20px 22px',
                boxShadow: 'var(--card-shadow)',
                display: 'flex',
                flexDirection: 'column',
                gap: '14px',
                minWidth: 0,
              }}
            >
              <div>
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    fontSize: '11px',
                    fontWeight: 700,
                    textTransform: 'uppercase',
                    letterSpacing: '0.05em',
                    color: 'var(--ink-muted)',
                  }}
                >
                  <Newspaper size={13} aria-hidden="true" />
                  <span>Report &amp; Disclosure Coverage</span>
                </div>
                <h2
                  style={{
                    margin: '3px 0 0',
                    fontSize: '15.5px',
                    fontWeight: 700,
                    color: 'var(--ink-primary)',
                  }}
                >
                  Surrounding IPO, Quarterly &amp; Annual Report News
                </h2>
              </div>

              {brief.surrounding_news.length === 0 ? (
                <p
                  style={{
                    margin: 0,
                    fontSize: '13px',
                    color: 'var(--ink-secondary)',
                  }}
                >
                  No additional report announcements found for this period.
                </p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                  {brief.surrounding_news.map((news) => {
                    const catPalette = getCategoryPillPalette(news.category);
                    return (
                      <article
                        key={news.id}
                        style={{
                          padding: '13px 15px',
                          borderRadius: '9px',
                          backgroundColor: 'var(--surface-2)',
                          border: '1px solid var(--border-1)',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: '7px',
                          minWidth: 0,
                        }}
                      >
                        <div
                          style={{
                            display: 'flex',
                            flexWrap: 'wrap',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: '6px',
                          }}
                        >
                          <span
                            style={{
                              padding: '1.5px 7px',
                              borderRadius: '4px',
                              fontSize: '10.5px',
                              fontWeight: 700,
                              backgroundColor: catPalette.bg,
                              color: catPalette.text,
                              border: `1px solid ${catPalette.border}`,
                            }}
                          >
                            {catPalette.label}
                          </span>
                          <span
                            className="tabular-mono"
                            style={{
                              fontSize: '11px',
                              color: 'var(--ink-muted)',
                            }}
                          >
                            {news.source} · {news.published_at}
                          </span>
                        </div>

                        <h3
                          style={{
                            margin: 0,
                            fontSize: '13.5px',
                            fontWeight: 600,
                            color: 'var(--ink-primary)',
                            lineHeight: 1.4,
                          }}
                        >
                          {news.headline}
                        </h3>

                        {news.summary && (
                          <p
                            style={{
                              margin: 0,
                              fontSize: '12.5px',
                              color: 'var(--ink-secondary)',
                              lineHeight: 1.5,
                            }}
                          >
                            {news.summary}
                          </p>
                        )}

                        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                          <a
                            href={news.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              gap: '4px',
                              fontSize: '12px',
                              fontWeight: 600,
                              color: 'var(--ink-primary)',
                              textDecoration: 'none',
                            }}
                          >
                            <span>Read Coverage</span>
                            <ArrowUpRight size={13} aria-hidden="true" />
                          </a>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </section>
  );
};

export default CompanyFilingBriefView;
