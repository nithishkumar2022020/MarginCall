import React from 'react';
import type { AuditReport } from '../types/vericall';

interface ExecutiveCredibilityDialProps {
  report: AuditReport;
}

export const ExecutiveCredibilityDial: React.FC<ExecutiveCredibilityDialProps> = ({
  report,
}) => {
  const score = Math.max(0, Math.min(100, Math.round(report.executive_credibility_index)));
  const cards = report.discrepancy_cards || [];

  const criticalCount = cards.filter((c) => c.severity === 'CRITICAL').length;
  const highCount = cards.filter((c) => c.severity === 'HIGH').length;
  const mediumCount = cards.filter((c) => c.severity === 'MEDIUM').length;

  const claimsPool =
    report.all_audio_claims && report.all_audio_claims.length > 0
      ? report.all_audio_claims
      : cards.map((c) => c.audio_claim);

  const avgHedging =
    claimsPool.length > 0
      ? claimsPool.reduce((acc, c) => acc + (c.vocal_hedging_score || 0), 0) /
        claimsPool.length
      : 0;

  const highStressClaims = claimsPool.filter((c) => (c.vocal_hedging_score || 0) >= 0.7).length;

  const arcRadius = 56;
  const arcCircumference = Math.PI * arcRadius;
  const dashOffset = arcCircumference * (1 - score / 100);

  const postureLabel =
    score < 55
      ? 'ELEVATED_EVASION_RISK'
      : score < 75
        ? 'MATERIAL_DIVERGENCE'
        : 'BROADLY_ALIGNED';

  const strokeColor =
    score < 55 ? '#991b1b' : score < 75 ? '#92400e' : '#1c1917';

  return (
    <section className="sheet-panel" aria-label="Executive Credibility Scorecard">
      <div className="sheet-panel-header">
        <div>
          <div className="sheet-panel-kicker">
            {report.ticker} · {report.fiscal_period}
          </div>
          <h2 className="sheet-panel-title">{report.company_name}</h2>
        </div>
        <span
          className={`severity-badge ${
            score < 55
              ? 'severity-CRITICAL'
              : score < 75
                ? 'severity-HIGH'
                : 'severity-MEDIUM'
          }`}
        >
          {postureLabel.replace(/_/g, ' ')}
        </span>
      </div>

      <div className="sheet-panel-body">
        <div className="credibility-grid">
          {/* Editorial Semicircular Credibility Index Gauge */}
          <div className="credibility-dial-box">
            <svg
              width="148"
              height="86"
              viewBox="0 0 148 86"
              aria-label={`Executive Credibility Index ${score} out of 100`}
            >
              <path
                d="M 18 74 A 56 56 0 0 1 130 74"
                fill="none"
                stroke="#d8d1c3"
                strokeWidth="10"
                strokeLinecap="butt"
              />
              <path
                d="M 18 74 A 56 56 0 0 1 130 74"
                fill="none"
                stroke={strokeColor}
                strokeWidth="10"
                strokeLinecap="butt"
                strokeDasharray={arcCircumference}
                strokeDashoffset={dashOffset}
              />
              <text
                x="74"
                y="62"
                textAnchor="middle"
                style={{
                  fontFamily: 'var(--font-mono)',
                  fontSize: '26px',
                  fontWeight: 600,
                  fill: 'var(--text-primary)',
                }}
              >
                {score}
              </text>
              <text
                x="74"
                y="78"
                textAnchor="middle"
                style={{
                  fontFamily: 'var(--font-mono)',
                  fontSize: '9px',
                  letterSpacing: '0.08em',
                  fill: 'var(--text-secondary)',
                }}
              >
                CREDIBILITY / 100
              </text>
            </svg>
          </div>

          {/* Executive Summary in Newsreader */}
          <div>
            <div
              className="sheet-panel-kicker"
              style={{ marginBottom: '0.35rem' }}
            >
              Forensic Synthesis Opinion
            </div>
            <p className="executive-summary-prose">{report.executive_summary}</p>
          </div>
        </div>

        {/* Severity Breakdown & Vocal Hedging Distribution */}
        <div className="scorecard-metrics-strip">
          <div className="metric-stat-cell">
            <div className="sheet-panel-kicker">Critical Findings</div>
            <div
              className="tabular-mono"
              style={{
                fontSize: '1.08rem',
                fontWeight: 600,
                color: criticalCount > 0 ? 'var(--sev-critical-text)' : 'var(--text-primary)',
                marginTop: '0.15rem',
              }}
            >
              {criticalCount}
            </div>
          </div>

          <div className="metric-stat-cell">
            <div className="sheet-panel-kicker">High / Medium</div>
            <div
              className="tabular-mono"
              style={{ fontSize: '1.08rem', fontWeight: 600, marginTop: '0.15rem' }}
            >
              {highCount} / {mediumCount}
            </div>
          </div>

          <div className="metric-stat-cell">
            <div className="sheet-panel-kicker">Mean Vocal Hedging</div>
            <div
              className="tabular-mono"
              style={{ fontSize: '1.08rem', fontWeight: 600, marginTop: '0.15rem' }}
            >
              {(avgHedging * 100).toFixed(0)}%
            </div>
            <div
              style={{
                marginTop: '0.28rem',
                height: '4px',
                backgroundColor: 'var(--border-hairline)',
                borderRadius: '2px',
                overflow: 'hidden',
              }}
            >
              <div
                style={{
                  width: `${Math.min(100, Math.round(avgHedging * 100))}%`,
                  height: '100%',
                  backgroundColor: avgHedging >= 0.7 ? '#991b1b' : '#1c1917',
                }}
              />
            </div>
          </div>

          <div className="metric-stat-cell">
            <div className="sheet-panel-kicker">Stress-Clustered Claims</div>
            <div
              className="tabular-mono"
              style={{ fontSize: '1.08rem', fontWeight: 600, marginTop: '0.15rem' }}
            >
              {highStressClaims} / {claimsPool.length}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};
