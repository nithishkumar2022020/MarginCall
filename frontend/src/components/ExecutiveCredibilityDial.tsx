import React from 'react';
import { DATASET_DESCRIPTORS, type AuditReport } from '../types/vericall';

interface ExecutiveCredibilityDialProps {
  report: AuditReport;
}

export const ExecutiveCredibilityDial: React.FC<ExecutiveCredibilityDialProps> = ({
  report,
}) => {
  const [expandedSummary, setExpandedSummary] = React.useState(false);
  const score = Math.max(0, Math.min(100, Math.round(report.executive_credibility_index)));
  const cards = report.discrepancy_cards || [];
  const descriptor = DATASET_DESCRIPTORS[report.dataset_key] ?? DATASET_DESCRIPTORS.US_10Q;

  const flaggedClaimIds = new Set(cards.map((c) => c.audio_claim.claim_id));
  const allClaims = report.all_audio_claims || [];
  const verifiedAccurateCount = allClaims.filter(
    (c) => !flaggedClaimIds.has(c.claim_id),
  ).length;

  const claimsPool = allClaims.length > 0 ? allClaims : cards.map((c) => c.audio_claim);
  const highHesitationCount = claimsPool.filter(
    (c) => (c.vocal_hedging_score || 0) >= 0.7,
  ).length;

  const trustLabel =
    score < 55
      ? 'Low Trust · Big Gaps'
      : score < 75
        ? 'Mixed · Check Details'
        : 'High Trust · Matches Report';

  const ringStroke =
    score < 55 ? 'var(--e2-actual)' : score < 75 ? '#f59e0b' : 'var(--e2-ok)';
  const trustToneColor =
    score < 55
      ? 'var(--sev-critical-text)'
      : score < 75
        ? 'var(--sev-high-text)'
        : 'var(--verified-text)';

  const radius = 26;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference * (1 - score / 100);

  return (
    <section className="report-hero" aria-label="Executive Credibility Scorecard">
      <div className="e2-hero-grid">
        <div style={{ minWidth: 0 }}>
          <div className="hero-eyebrow">
            <span className="e2-status-chip">
              <span className="verified-dot" aria-hidden="true" />
              Fact-Checked Report
            </span>
            <span className="tabular-mono">
              <strong>{report.ticker}</strong>
            </span>
            <span>·</span>
            <span>{report.fiscal_period}</span>
            <span>·</span>
            <span>
              Compared against <strong>{descriptor.filingTitle}</strong> ({descriptor.currencyHint})
            </span>
          </div>

          <h2 className="hero-company-name sheet-panel-title">{report.company_name}</h2>

          <div>
            <p
              className="hero-verdict-prose"
              style={
                expandedSummary
                  ? undefined
                  : {
                      display: '-webkit-box',
                      WebkitLineClamp: 2,
                      WebkitBoxOrient: 'vertical',
                      overflow: 'hidden',
                    }
              }
            >
              {report.executive_summary}
            </p>
            {report.executive_summary && report.executive_summary.length > 180 && (
              <button
                type="button"
                onClick={() => setExpandedSummary((prev) => !prev)}
                style={{
                  border: 0,
                  background: 'none',
                  padding: '0.22rem 0 0',
                  fontSize: '0.74rem',
                  fontWeight: 600,
                  color: 'var(--ink-secondary)',
                  cursor: 'pointer',
                  textDecoration: 'underline',
                  textUnderlineOffset: '3px',
                }}
              >
                {expandedSummary ? 'Show shorter summary' : 'Read full summary'}
              </button>
            )}
          </div>
        </div>

        {/* Option E2 Radial Trust Ring */}
        <div className="e2-meter-block">
          <div className="e2-ring-wrap">
            <svg
              width="64"
              height="64"
              viewBox="0 0 64 64"
              aria-label={`Executive Credibility Index ${score} out of 100`}
              role="img"
            >
              <circle
                cx="32"
                cy="32"
                r={radius}
                fill="none"
                stroke="var(--ring-track)"
                strokeWidth="5"
              />
              <circle
                cx="32"
                cy="32"
                r={radius}
                fill="none"
                stroke={ringStroke}
                strokeWidth="5"
                strokeDasharray={circumference.toFixed(2)}
                strokeDashoffset={dashOffset.toFixed(2)}
                transform="rotate(-90 32 32)"
                style={{ transition: 'stroke-dashoffset 520ms cubic-bezier(0.16, 1, 0.3, 1)' }}
              />
            </svg>
            <span className="e2-ring-num tabular-mono">{score}</span>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.15rem' }}>
            <span
              style={{
                fontSize: '0.74rem',
                fontWeight: 600,
                color: 'var(--ink-muted)',
              }}
            >
              Trust Score
            </span>
            <span style={{ fontSize: '0.79rem', fontWeight: 600, color: trustToneColor }}>
              {trustLabel}
            </span>
            <span style={{ fontSize: '0.75rem', color: 'var(--ink-muted)' }}>
              Out of 100
            </span>
          </div>
        </div>
      </div>

      {/* Plain-English Quick Numbers */}
      <div className="plain-stats-row">
        <div className="plain-stat">
          <span
            className="plain-stat-value tabular-mono"
            style={{ color: cards.length > 0 ? 'var(--sev-critical-text)' : 'var(--verified-text)' }}
          >
            {cards.length} {cards.length === 1 ? 'Red Flag' : 'Red Flags'}
          </span>
          <span className="plain-stat-label">Where the call didn&apos;t match the report</span>
        </div>

        <div className="plain-stat">
          <span
            className="plain-stat-value tabular-mono"
            style={{ color: 'var(--verified-text)' }}
          >
            {verifiedAccurateCount} Checked Out
          </span>
          <span className="plain-stat-label">Numbers that matched the filing</span>
        </div>

        <div className="plain-stat">
          <span className="plain-stat-value tabular-mono">
            {highHesitationCount} of {claimsPool.length} Moments
          </span>
          <span className="plain-stat-label">Speaker sounded noticeably unsure</span>
        </div>
      </div>
    </section>
  );
};
