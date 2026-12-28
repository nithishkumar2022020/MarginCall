import React, { useMemo, useState } from 'react';
import { BookOpen, FileWarning, Headphones, ThumbsUp, Volume2 } from 'lucide-react';
import {
  DATASET_DESCRIPTORS,
  FEEDBACK_TAGS_SEEDED,
  formatAcousticMarker,
  formatCategoryLabel,
  formatDecimalDisplay,
  formatSignedBps,
  formatSignedPct,
  type AuditReport,
  type DiscrepancyCard,
  type SeededFeedbackTag,
  type SeverityLevel,
} from '../types/vericall';
import { HistoricalDriftTimeline } from './HistoricalDriftTimeline';
import { SandboxProofInspector } from './SandboxProofInspector';

type SeverityFilter = 'ALL' | SeverityLevel;

interface DiscrepancyCardListProps {
  report: AuditReport;
  focusedCardId: string | null;
  onSelectCardEvidence: (card: DiscrepancyCard) => void;
  onSeekAudioSec: (seconds: number, cardId: string) => void;
  onJumpPdfPage: (page: number, citationLabel: string, cardId: string) => void;
  onSubmitFeedbackTag: (tag: SeededFeedbackTag, cardId: string) => void;
  votedKeys: Record<string, boolean>;
}

const SEVERITY_RANK: Record<SeverityLevel, number> = {
  CRITICAL: 0,
  HIGH: 1,
  MEDIUM: 2,
};

export const DiscrepancyCardList: React.FC<DiscrepancyCardListProps> = ({
  report,
  focusedCardId,
  onSelectCardEvidence,
  onSeekAudioSec,
  onJumpPdfPage,
  onSubmitFeedbackTag,
  votedKeys,
}) => {
  const [severityFilter, setSeverityFilter] = useState<SeverityFilter>('ALL');

  const sortedCards = useMemo(() => {
    const raw = [...(report.discrepancy_cards || [])];
    raw.sort((a, b) => (SEVERITY_RANK[a.severity] ?? 9) - (SEVERITY_RANK[b.severity] ?? 9));
    if (severityFilter === 'ALL') {
      return raw;
    }
    return raw.filter((c) => c.severity === severityFilter);
  }, [report.discrepancy_cards, severityFilter]);

  const counts = useMemo(() => {
    const all = report.discrepancy_cards || [];
    return {
      ALL: all.length,
      CRITICAL: all.filter((c) => c.severity === 'CRITICAL').length,
      HIGH: all.filter((c) => c.severity === 'HIGH').length,
      MEDIUM: all.filter((c) => c.severity === 'MEDIUM').length,
    };
  }, [report.discrepancy_cards]);

  const descriptor = DATASET_DESCRIPTORS[report.dataset_key] ?? DATASET_DESCRIPTORS.US_10Q;

  return (
    <section aria-label="Ranked Forensic Discrepancy Ledger">
      {/* Filter Header */}
      <div
        className="sheet-panel"
        style={{ marginBottom: 'var(--card-gap)' }}
      >
        <div className="sheet-panel-header" style={{ borderBottom: 0 }}>
          <div>
            <div className="sheet-panel-kicker">
              Cross-Examination Findings · Click Timestamp or Page Pill to Sync Evidence
            </div>
            <h2 className="sheet-panel-title">
              Ranked Material Discrepancy Cards ({sortedCards.length})
            </h2>
          </div>

          <div className="segmented-group" role="group" aria-label="Filter by Severity">
            {(['ALL', 'CRITICAL', 'HIGH', 'MEDIUM'] as SeverityFilter[]).map((lvl) => (
              <button
                key={lvl}
                type="button"
                data-testid={`filter-severity-${lvl}`}
                className={`segmented-pill tabular-mono ${
                  severityFilter === lvl ? 'is-active' : ''
                }`}
                onClick={() => setSeverityFilter(lvl)}
              >
                {lvl} ({counts[lvl]})
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Cards Stack */}
      {sortedCards.length === 0 ? (
        <div className="sheet-panel">
          <div
            className="sheet-panel-body"
            style={{ textAlign: 'center', color: 'var(--text-secondary)', padding: '2rem' }}
          >
            <FileWarning size={22} style={{ marginBottom: '0.4rem', opacity: 0.7 }} />
            <div>No forensic discrepancy cards match severity filter &ldquo;{severityFilter}&rdquo;.</div>
          </div>
        </div>
      ) : (
        <div className="discrepancy-stack">
          {sortedCards.map((card, cardIndex) => {
            const isFocused = focusedCardId === card.card_id;
            const claim = card.audio_claim;
            const reality = card.filing_reality;
            const math = card.verified_math;
            const pageCitationText = `${descriptor.filingTitle} · p. ${reality.page_number}`;
            const fullCitationBanner = `${reality.statement_or_table} · p. ${reality.page_number}`;

            return (
              <article
                key={card.card_id}
                data-testid={`discrepancy-card-${cardIndex}`}
                className={`discrepancy-card ${isFocused ? 'is-focused' : ''}`}
                onClick={() => onSelectCardEvidence(card)}
              >
                {/* Top Meta Row: Severity + Category + Synced Citation Pills */}
                <div className="card-meta-row">
                  <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.45rem' }}>
                    <span className={`severity-badge severity-${card.severity}`}>
                      {card.severity}
                    </span>
                    <span
                      className="tabular-mono"
                      style={{
                        fontSize: '0.69rem',
                        fontWeight: 600,
                        letterSpacing: '0.05em',
                        color: 'var(--text-secondary)',
                      }}
                    >
                      {formatCategoryLabel(card.category)}
                    </span>
                  </div>

                  <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.4rem' }}>
                    <button
                      type="button"
                      data-testid={`seek-audio-pill-${card.card_id}`}
                      className="citation-pill"
                      onClick={(e) => {
                        e.stopPropagation();
                        onSeekAudioSec(claim.audio_timestamp_sec, card.card_id);
                      }}
                      title={`Seek earnings audio to ${claim.timestamp_mm_ss} (${claim.audio_timestamp_sec}s)`}
                    >
                      <Headphones size={12} />
                      {claim.speaker_role} · {claim.timestamp_mm_ss}
                    </button>

                    <button
                      type="button"
                      data-testid={`jump-pdf-pill-${card.card_id}`}
                      className="citation-pill"
                      onClick={(e) => {
                        e.stopPropagation();
                        onJumpPdfPage(reality.page_number, fullCitationBanner, card.card_id);
                      }}
                      title={`Jump statutory PDF viewer to #page=${reality.page_number}`}
                    >
                      <BookOpen size={12} />
                      {pageCitationText}
                    </button>
                  </div>
                </div>

                {/* Editorial Serif Headline */}
                <h3 className="card-headline">{card.headline}</h3>

                {/* Side-by-Side Executive Audio Claim vs Statutory Filing Reality */}
                <div className="comparison-ledger-grid">
                  {/* Left: Executive Audio Claim */}
                  <div className="comparison-box">
                    <div className="comparison-box-label">
                      <span>
                        <Volume2
                          size={12}
                          style={{ display: 'inline', verticalAlign: '-2px', marginRight: '4px' }}
                        />
                        Executive Audio Claim ({claim.speaker_role})
                      </span>
                      <span className="tabular-mono">
                        Hedging: {(claim.vocal_hedging_score * 100).toFixed(0)}%
                      </span>
                    </div>

                    <blockquote className="verbatim-quote">
                      &ldquo;{claim.verbatim_quote}&rdquo;
                    </blockquote>

                    <div
                      style={{
                        display: 'flex',
                        flexWrap: 'wrap',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: '0.35rem',
                        marginTop: 'auto',
                        paddingTop: '0.35rem',
                      }}
                    >
                      <span className="tabular-mono" style={{ fontSize: '0.73rem', fontWeight: 600 }}>
                        Claimed: {claim.claimed_value_raw} ({claim.comparison_basis})
                      </span>

                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.28rem' }}>
                        {(claim.acoustic_markers || []).map((marker) => (
                          <span key={marker} className="acoustic-chip">
                            {formatAcousticMarker(marker)}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>

                  {/* Right: Statutory Filing Reality */}
                  <div className="comparison-box">
                    <div className="comparison-box-label">
                      <span>Statutory Filing Reality ({reality.accounting_standard})</span>
                      <span className="tabular-mono">p. {reality.page_number}</span>
                    </div>

                    <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--text-primary)' }}>
                      {reality.statement_or_table}
                    </div>

                    <table className="statutory-table">
                      <tbody>
                        <tr>
                          <th>Line Item</th>
                          <td className="num">{reality.metric_name}</td>
                        </tr>
                        <tr>
                          <th>Current Period ({reality.unit})</th>
                          <td className="num">{formatDecimalDisplay(reality.current_period_value)}</td>
                        </tr>
                        <tr>
                          <th>Prior Period ({reality.comparison_basis})</th>
                          <td className="num">{formatDecimalDisplay(reality.prior_period_value)}</td>
                        </tr>
                        <tr>
                          <th>Verified Sandbox Delta</th>
                          <td
                            className="num"
                            style={{ color: 'var(--sev-critical-text)' }}
                          >
                            {formatSignedBps(math.computed_bps_delta)} ({formatSignedPct(math.computed_pct_delta)})
                          </td>
                        </tr>
                      </tbody>
                    </table>

                    {(reality.footnote_ref || reality.footnote_disclosure_risk) && (
                      <div
                        style={{
                          fontSize: '0.72rem',
                          color: 'var(--text-secondary)',
                          backgroundColor: 'var(--surface-primary)',
                          border: '1px solid var(--border-hairline)',
                          borderRadius: '2px',
                          padding: '0.38rem 0.5rem',
                        }}
                      >
                        {reality.footnote_ref && (
                          <strong style={{ color: 'var(--text-primary)', display: 'block' }}>
                            {reality.footnote_ref}
                          </strong>
                        )}
                        {reality.footnote_disclosure_risk}
                      </div>
                    )}
                  </div>
                </div>

                {/* Forensic Analysis Prose */}
                <p className="forensic-prose">{card.forensic_analysis}</p>

                {/* BigQuery Multi-Quarter Historical Drift Timeline */}
                <HistoricalDriftTimeline
                  matches={card.historical_drift}
                  currentPeriodLabel={report.fiscal_period}
                  currentClaimSummary={`${claim.speaker_role}: "${claim.claimed_value_raw}" vs Statutory ${formatDecimalDisplay(reality.current_period_value)} (${reality.unit})`}
                />

                {/* Expandable Deterministic Python Decimal Proof Drawer */}
                <SandboxProofInspector
                  verifiedMath={math}
                  defaultOpen={cardIndex === 0}
                />

                {/* Seeded Institutional Reviewer Feedback Tags */}
                <div
                  className="feedback-tags-bar"
                  onClick={(e) => e.stopPropagation()}
                >
                  <span className="sheet-panel-kicker">
                    Institutional Review Calibration
                  </span>

                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.4rem' }}>
                    {FEEDBACK_TAGS_SEEDED.map((tag) => {
                      const count = report.feedback_counts?.[tag] ?? 0;
                      const voteKey = `${report.audit_id}:${card.card_id}:${tag}`;
                      const hasVoted = Boolean(votedKeys[voteKey]);
                      const tagSlug = tag.toLowerCase().replace(/\s+/g, '-');

                      return (
                        <button
                          key={tag}
                          type="button"
                          data-testid={`feedback-tag-${cardIndex}-${tagSlug}`}
                          className={`feedback-tag-btn ${hasVoted ? 'is-voted' : ''}`}
                          onClick={() => onSubmitFeedbackTag(tag, card.card_id)}
                        >
                          <ThumbsUp size={11} />
                          <span>{tag}</span>
                          <span className="tabular-mono" style={{ fontWeight: 600 }}>
                            {count}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
};
