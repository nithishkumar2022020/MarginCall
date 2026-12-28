import React from 'react';
import type { DriftClassification, HistoricalClaimMatch } from '../types/vericall';

interface HistoricalDriftTimelineProps {
  matches: HistoricalClaimMatch[];
  currentPeriodLabel: string;
  currentClaimSummary: string;
}

function friendlyDriftLabel(classification: DriftClassification): string {
  switch (classification) {
    case 'REPEATED_ONE_OFF':
      return 'Repeated "One-Off" Excuse';
    case 'GUIDANCE_WALKBACK':
      return 'Walked Back Earlier Guidance';
    case 'KPI_DEFINITION_SHIFT':
      return 'Changed Metric Definition';
    case 'CONSISTENT':
      return 'Consistent With Past Quarter';
    default:
      return String(classification).replace(/_/g, ' ');
  }
}

export const HistoricalDriftTimeline: React.FC<HistoricalDriftTimelineProps> = ({
  matches,
  currentPeriodLabel,
  currentClaimSummary,
}) => {
  if (!matches || matches.length === 0) {
    return (
      <div className="desk-padded-scroll">
        <div className="proof-card" style={{ color: 'var(--ink-secondary)', fontSize: '0.85rem' }}>
          No conflicting prior-quarter statements were flagged for this metric.
        </div>
      </div>
    );
  }

  return (
    <div className="desk-padded-scroll" aria-label="Past Quarters History">
      <div>
        <div style={{ fontSize: '0.88rem', fontWeight: 600, color: 'var(--ink-primary)' }}>
          What Management Said About This in Past Quarters
        </div>
        <div style={{ fontSize: '0.78rem', color: 'var(--ink-secondary)', marginTop: '0.2rem' }}>
          Comparing historical quarterly transcripts and filings to spot repeated excuses or shifting definitions.
        </div>
      </div>

      {matches.map((match, idx) => (
        <div key={`${match.prior_period}-${idx}`} className="proof-card">
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '0.5rem',
              marginBottom: '0.45rem',
            }}
          >
            <div>
              <strong className="tabular-mono" style={{ fontSize: '0.84rem' }}>
                {match.prior_period}
              </strong>
              <span style={{ fontSize: '0.76rem', color: 'var(--ink-muted)', marginLeft: '0.5rem' }}>
                · {match.speaker_or_section}
              </span>
            </div>
            <span
              className={`delta-tag ${
                match.drift_classification === 'CONSISTENT' ? 'delta-MEDIUM' : 'delta-HIGH'
              }`}
              style={{ fontSize: '0.7rem' }}
            >
              {friendlyDriftLabel(match.drift_classification)}
            </span>
          </div>

          <blockquote className="spoken-quote" style={{ margin: '0.35rem 0' }}>
            &ldquo;{match.prior_quote}&rdquo;
          </blockquote>

          {match.prior_reported_value !== null && match.prior_reported_value !== undefined && (
            <div style={{ fontSize: '0.76rem', color: 'var(--ink-secondary)', marginTop: '0.35rem' }}>
              Filed figure that quarter:{' '}
              <strong className="tabular-mono" style={{ color: 'var(--ink-primary)' }}>
                {match.prior_reported_value}
                {match.unit ? ` ${match.unit}` : ''}
              </strong>
            </div>
          )}
        </div>
      ))}

      {/* Current Quarter Comparison Node */}
      <div
        className="proof-card"
        style={{
          borderLeft: '3px solid var(--ink-primary)',
          backgroundColor: 'var(--surface-warm)',
        }}
      >
        <div style={{ fontSize: '0.8rem', fontWeight: 600, marginBottom: '0.3rem' }}>
          {currentPeriodLabel} (This Call)
        </div>
        <div style={{ fontSize: '0.83rem', color: 'var(--ink-primary)', lineHeight: 1.5 }}>
          {currentClaimSummary}
        </div>
      </div>
    </div>
  );
};
