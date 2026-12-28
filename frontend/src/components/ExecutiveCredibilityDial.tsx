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
      ? 'Low Credibility'
      : score < 75
        ? 'Mixed Credibility'
        : 'High Credibility';

  const pillModifier =
    score < 55 ? '' : score < 75 ? 'is-moderate' : 'is-good';

  const radius = 7.5;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference * (1 - score / 100);

  return (
    <section className="report-hero" aria-label="Executive Credibility Scorecard">
      {/* Plain-English Context Line: What is being compared */}
      <div className="hero-eyebrow">
        <span className="verified-dot" aria-hidden="true" />
        <span>
          <strong>{report.ticker}</strong> · {report.fiscal_period}
        </span>
        <span>·</span>
        <span>
          Checked earnings call audio against official <strong>{descriptor.filingTitle}</strong> ({descriptor.currencyHint})
        </span>
      </div>

      {/* Company Name + Plain-English Trust Score */}
      <div className="hero-title-row">
        <h2 className="hero-company-name sheet-panel-title">{report.company_name}</h2>

        <div
          className={`trust-score-pill ${pillModifier}`}
          title="0 to 100 credibility score comparing spoken executive claims against audited statutory numbers"
        >
          <svg
            width="18"
            height="18"
            viewBox="0 0 20 20"
            aria-label={`Executive Credibility Index ${score} out of 100`}
            role="img"
            style={{ flexShrink: 0, alignSelf: 'center' }}
          >
            <circle
              cx="10"
              cy="10"
              r={radius}
              fill="none"
              stroke="currentColor"
              strokeOpacity="0.22"
              strokeWidth="2.4"
            />
            <circle
              cx="10"
              cy="10"
              r={radius}
              fill="none"
              stroke="currentColor"
              strokeWidth="2.4"
              strokeDasharray={circumference.toFixed(2)}
              strokeDashoffset={dashOffset.toFixed(2)}
              strokeLinecap="round"
              transform="rotate(-90 10 10)"
            />
          </svg>
          <span className="trust-score-number tabular-mono">{score}/100</span>
          <span>· {trustLabel}</span>
        </div>
      </div>

      {/* Plain-English Bottom-Line Takeaway (Concise 2-Line Default + Expand) */}
      <div style={{ margin: '0.65rem 0 0.85rem' }}>
        <p
          className="hero-verdict-prose"
          style={
            expandedSummary
              ? { margin: 0, fontSize: '1.02rem' }
              : {
                  margin: 0,
                  fontSize: '1.02rem',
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
              padding: '0.2rem 0 0',
              fontSize: '0.76rem',
              fontWeight: 600,
              color: 'var(--ink-secondary)',
              cursor: 'pointer',
              textDecoration: 'underline',
              textUnderlineOffset: '3px',
            }}
          >
            {expandedSummary ? 'Show brief summary' : 'Read full audit summary'}
          </button>
        )}
      </div>

      {/* Scannable Key Numbers (Zero Nested Boxes) */}
      <div className="plain-stats-row">
        <div className="plain-stat">
          <span
            className="plain-stat-value tabular-mono"
            style={{ color: cards.length > 0 ? 'var(--sev-critical-text)' : 'var(--ink-primary)' }}
          >
            {cards.length} {cards.length === 1 ? 'Contradiction' : 'Contradictions'}
          </span>
          <span className="plain-stat-label">Call vs. filing mismatches</span>
        </div>

        <div className="plain-stat">
          <span
            className="plain-stat-value tabular-mono"
            style={{ color: 'var(--verified-text)' }}
          >
            {verifiedAccurateCount} Verified Accurate
          </span>
          <span className="plain-stat-label">Claims matching the filing</span>
        </div>

        <div className="plain-stat">
          <span className="plain-stat-value tabular-mono">
            {highHesitationCount} of {claimsPool.length} Claims
          </span>
          <span className="plain-stat-label">Showed high voice hesitation</span>
        </div>
      </div>
    </section>
  );
};
