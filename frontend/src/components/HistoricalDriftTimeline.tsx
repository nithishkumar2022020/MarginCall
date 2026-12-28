import React from 'react';
import { GitCommitHorizontal } from 'lucide-react';
import type { DriftClassification, HistoricalClaimMatch } from '../types/vericall';

interface HistoricalDriftTimelineProps {
  matches: HistoricalClaimMatch[];
  currentPeriodLabel: string;
  currentClaimSummary: string;
}

function getDriftBadgeClass(classification: DriftClassification): string {
  switch (classification) {
    case 'REPEATED_ONE_OFF':
      return 'severity-CRITICAL';
    case 'GUIDANCE_WALKBACK':
    case 'KPI_DEFINITION_SHIFT':
      return 'severity-HIGH';
    default:
      return 'severity-MEDIUM';
  }
}

export const HistoricalDriftTimeline: React.FC<HistoricalDriftTimelineProps> = ({
  matches,
  currentPeriodLabel,
  currentClaimSummary,
}) => {
  if (!matches || matches.length === 0) {
    return null;
  }

  return (
    <div className="drift-strip" aria-label="BigQuery Multi-Quarter Narrative Drift">
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '0.4rem',
        }}
      >
        <span className="comparison-box-label">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}>
            <GitCommitHorizontal size={13} />
            Multi-Quarter Narrative Drift (BigQuery Vector Search · gemini-embedding-2)
          </span>
        </span>
        <span className={`severity-badge ${getDriftBadgeClass(matches[matches.length - 1].drift_classification)}`}>
          {matches[matches.length - 1].drift_classification.replace(/_/g, ' ')}
        </span>
      </div>

      <div className="drift-quarters-grid">
        {matches.map((match, idx) => (
          <div key={`${match.prior_period}-${idx}`} className="drift-quarter-node">
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '0.35rem',
                marginBottom: '0.25rem',
              }}
            >
              <strong className="tabular-mono" style={{ fontSize: '0.72rem' }}>
                {match.prior_period}
              </strong>
              <span
                className="tabular-mono"
                style={{ fontSize: '0.66rem', color: 'var(--text-secondary)' }}
                title="Cosine similarity in quarterly_corpus"
              >
                sim {(match.cosine_similarity ?? 0).toFixed(2)}
              </span>
            </div>
            <div
              style={{
                fontSize: '0.69rem',
                color: 'var(--text-secondary)',
                marginBottom: '0.25rem',
              }}
            >
              {match.speaker_or_section}
            </div>
            <p
              className="editorial-serif"
              style={{
                margin: 0,
                fontStyle: 'italic',
                fontSize: '0.79rem',
                lineHeight: 1.4,
              }}
            >
              &ldquo;{match.prior_quote}&rdquo;
            </p>
            {match.prior_reported_value !== null &&
              match.prior_reported_value !== undefined && (
                <div
                  className="tabular-mono"
                  style={{
                    marginTop: '0.3rem',
                    fontSize: '0.69rem',
                    fontWeight: 600,
                    color: 'var(--text-primary)',
                  }}
                >
                  Reported: {match.prior_reported_value}
                  {match.unit ? ` ${match.unit}` : ''}
                </div>
              )}
          </div>
        ))}

        {/* Current Period Anchor Node */}
        <div
          className="drift-quarter-node"
          style={{ borderColor: 'var(--border-active)', backgroundColor: 'var(--surface-secondary)' }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              marginBottom: '0.25rem',
            }}
          >
            <strong className="tabular-mono" style={{ fontSize: '0.72rem' }}>
              {currentPeriodLabel} (Current)
            </strong>
            <span className="tabular-mono" style={{ fontSize: '0.65rem' }}>
              ACTIVE
            </span>
          </div>
          <p
            style={{
              margin: 0,
              fontSize: '0.76rem',
              lineHeight: 1.42,
              color: 'var(--text-primary)',
            }}
          >
            {currentClaimSummary}
          </p>
        </div>
      </div>
    </div>
  );
};
