import React from 'react';
import { DATASET_DESCRIPTORS, type AuditReport } from '../types/vericall';

interface ExecutiveCredibilityDialProps {
  report: AuditReport;
}

export const ExecutiveCredibilityDial: React.FC<ExecutiveCredibilityDialProps> = ({
  report,
}) => {
  const [expanded, setExpanded] = React.useState(false);
  const score = Math.max(0, Math.min(100, Math.round(report.executive_credibility_index)));
  const cards = report.discrepancy_cards || [];
  const descriptor = DATASET_DESCRIPTORS[report.dataset_key] ?? DATASET_DESCRIPTORS.US_10Q;

  const claimsPool =
    report.all_audio_claims && report.all_audio_claims.length > 0
      ? report.all_audio_claims
      : cards.map((c) => c.audio_claim);

  const avgHedgingPct =
    claimsPool.length > 0
      ? Math.round(
          (claimsPool.reduce((acc, c) => acc + (c.vocal_hedging_score || 0), 0) /
            claimsPool.length) *
            100,
        )
      : 0;

  const trustLabel =
    score < 55
      ? 'Low Trust · Big Gaps'
      : score < 75
        ? 'Mixed · Check Details'
        : 'High Trust · Matches Report';

  const ringStroke =
    score < 55 ? 'var(--accent-actual)' : score < 75 ? '#f59e0b' : 'var(--accent-ok)';
  const trustToneColor =
    score < 55
      ? 'var(--sev-critical-text)'
      : score < 75
        ? 'var(--sev-high-text)'
        : 'var(--verified-text)';

  const radius = 28;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference * (1 - score / 100);

  return (
    <section
      className="ev2-hero-panel report-hero"
      aria-label="Executive Credibility Scorecard"
    >
      <div style={{ minWidth: 0 }}>
        <div className="ev2-hero-eyebrow hero-eyebrow">
          <span className="ev2-status-chip">FACT-CHECKED REPORT</span>
          <span className="tabular-mono">{report.ticker}</span>
          <span>·</span>
          <span>{report.fiscal_period}</span>
          <span>·</span>
          <span>
            {descriptor.filingTitle} ({descriptor.currencyHint})
          </span>
        </div>

        <h2 className="ev2-hero-title hero-company-name sheet-panel-title">
          {report.company_name}
        </h2>

        <p
          className="ev2-hero-verdict"
          style={
            expanded
              ? undefined
              : {
                  display: '-webkit-box',
                  WebkitLineClamp: 3,
                  WebkitBoxOrient: 'vertical',
                  overflow: 'hidden',
                }
          }
        >
          {report.executive_summary}
        </p>
        {report.executive_summary && report.executive_summary.length > 260 && (
          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            style={{
              border: 0,
              background: 'none',
              padding: '4px 0 0',
              fontSize: '12px',
              fontWeight: 600,
              color: 'var(--accent-claim)',
              cursor: 'pointer',
            }}
          >
            {expanded ? 'Show concise summary' : 'Read full summary'}
          </button>
        )}
      </div>

      <div className="ev2-meter-block">
        <div className="ev2-ring-wrap">
          <svg
            className="ev2-ring-svg"
            viewBox="0 0 68 68"
            aria-label={`Executive Credibility Index ${score} out of 100`}
            role="img"
          >
            <circle className="ev2-ring-track" cx="34" cy="34" r={radius} />
            <circle
              className="ev2-ring-progress"
              cx="34"
              cy="34"
              r={radius}
              style={{
                stroke: ringStroke,
                strokeDasharray: circumference.toFixed(2),
                strokeDashoffset: dashOffset.toFixed(2),
              }}
            />
          </svg>
          <span className="ev2-ring-num tabular-mono">{score}</span>
        </div>

        <div className="ev2-meter-meta">
          <span className="ev2-meter-label">Trust Score</span>
          <span className="ev2-meter-risk" style={{ color: trustToneColor }}>
            {trustLabel}
          </span>
          <span className="ev2-meter-sub">
            Speaker hesitation: {avgHedgingPct}% avg
          </span>
        </div>
      </div>
    </section>
  );
};
