import React from 'react';
import {
  formatDecimalDisplay,
  formatUnitDisplay,
  type DiscrepancyCard,
  type DriftClassification,
  type HistoricalClaimMatch,
} from '../types/vericall';

interface HistoricalDriftTimelineProps {
  matches: HistoricalClaimMatch[];
  currentPeriodLabel: string;
  currentClaimSummary: string;
  allCards?: DiscrepancyCard[];
  onSelectCard?: (card: DiscrepancyCard) => void;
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
  allCards = [],
  onSelectCard,
}) => {
  const otherCardsWithDrift = allCards.filter(
    (c) => Array.isArray(c.historical_drift) && c.historical_drift.length > 0,
  );

  if (!matches || matches.length === 0) {
    return (
      <div className="desk-padded-scroll" aria-label="Past Quarters History">
        <div className="proof-card" style={{ fontSize: '13px', color: 'var(--ink-secondary)' }}>
          <strong style={{ color: 'var(--ink-primary)' }}>
            No prior-quarter contradiction flagged on this specific line item.
          </strong>
          {otherCardsWithDrift.length > 0 && (
            <div style={{ marginTop: '4px', fontSize: '12px', color: 'var(--ink-muted)' }}>
              Other findings on this call do show historical walkbacks or repeated &ldquo;one-off&rdquo; excuses across earlier quarters:
            </div>
          )}
        </div>

        {otherCardsWithDrift.map((card) =>
          card.historical_drift.map((m, idx) => (
            <div key={`${card.card_id}-${m.prior_period}-${idx}`} className="proof-card">
              <div
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: '8px',
                  marginBottom: '6px',
                }}
              >
                <div>
                  <strong className="tabular-mono" style={{ fontSize: '12.5px' }}>
                    {m.prior_period}
                  </strong>
                  <span style={{ fontSize: '12px', color: 'var(--ink-muted)', marginLeft: '6px' }}>
                    · {card.metric_name}
                  </span>
                </div>

                <span
                  className={`delta-tag ${
                    m.drift_classification === 'CONSISTENT' ? 'delta-MEDIUM' : 'delta-HIGH'
                  }`}
                >
                  {friendlyDriftLabel(m.drift_classification)}
                </span>
              </div>

              <div className="ev2-quote-box" style={{ padding: '10px 12px', margin: '6px 0' }}>
                <blockquote className="ev2-quote-text" style={{ fontSize: '14px' }}>
                  &ldquo;{m.prior_quote}&rdquo;
                </blockquote>
              </div>

              {onSelectCard && (
                <button
                  type="button"
                  className="inline-meta-link"
                  style={{ marginTop: '4px' }}
                  onClick={() => onSelectCard(card)}
                >
                  Switch to {card.metric_name} →
                </button>
              )}
            </div>
          )),
        )}
      </div>
    );
  }

  return (
    <div className="desk-padded-scroll" aria-label="Past Quarters History">
      <div>
        <div style={{ fontSize: '13.5px', fontWeight: 600, color: 'var(--ink-primary)' }}>
          What Management Said About This in Past Quarters
        </div>
        <div style={{ fontSize: '12px', color: 'var(--ink-muted)', marginTop: '2px' }}>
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
              gap: '8px',
              marginBottom: '6px',
            }}
          >
            <div>
              <strong className="tabular-mono" style={{ fontSize: '13px' }}>
                {match.prior_period}
              </strong>
              <span style={{ fontSize: '12px', color: 'var(--ink-muted)', marginLeft: '6px' }}>
                · {match.speaker_or_section}
              </span>
            </div>
            <span
              className={`delta-tag ${
                match.drift_classification === 'CONSISTENT' ? 'delta-MEDIUM' : 'delta-HIGH'
              }`}
            >
              {friendlyDriftLabel(match.drift_classification)}
            </span>
          </div>

          <div className="ev2-quote-box" style={{ padding: '10px 13px', margin: '6px 0' }}>
            <blockquote className="ev2-quote-text" style={{ fontSize: '14.5px' }}>
              &ldquo;{match.prior_quote}&rdquo;
            </blockquote>
          </div>

          {match.prior_reported_value !== null && match.prior_reported_value !== undefined && (
            <div style={{ fontSize: '12px', color: 'var(--ink-secondary)', marginTop: '6px' }}>
              Filed figure that quarter:{' '}
              <strong className="tabular-mono" style={{ color: 'var(--ink-primary)' }}>
                {formatDecimalDisplay(match.prior_reported_value)}
                {match.unit ? ` (${formatUnitDisplay(match.unit)})` : ''}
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
          backgroundColor: 'var(--surface-elevated)',
        }}
      >
        <div style={{ fontSize: '12.5px', fontWeight: 600, marginBottom: '4px' }}>
          {currentPeriodLabel} (This Call)
        </div>
        <div style={{ fontSize: '13px', color: 'var(--ink-primary)', lineHeight: 1.5 }}>
          {currentClaimSummary}
        </div>
      </div>
    </div>
  );
};
