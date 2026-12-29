import React, { useMemo, useState } from 'react';
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  History,
  Play,
  ThumbsUp,
} from 'lucide-react';
import {
  DATASET_DESCRIPTORS,
  FEEDBACK_TAGS_SEEDED,
  formatDecimalDisplay,
  formatSignedBps,
  formatSignedPct,
  type AcousticMarker,
  type AuditReport,
  type DiscrepancyCard,
  type DiscrepancyCategory,
  type SeededFeedbackTag,
  type SeverityLevel,
} from '../types/vericall';
import { classifyFriendlyError, FriendlyAnimojiState } from './FriendlyAnimojiState';
import { SandboxProofInspector } from './SandboxProofInspector';

export type EvidenceDeskTab = 'pdf' | 'history' | 'proof';
type LedgerFilter = 'ALL' | 'CRITICAL' | 'OTHER' | 'VERIFIED';

interface DiscrepancyCardListProps {
  report: AuditReport;
  focusedCardId: string | null;
  onSelectCardEvidence: (card: DiscrepancyCard, targetTab?: EvidenceDeskTab) => void;
  onPlayAudioAtSec: (seconds: number, cardId?: string) => void;
  onJumpPdfPage: (page: number, citationLabel: string, cardId: string) => void;
  onOpenEvidenceTab: (tab: EvidenceDeskTab, card: DiscrepancyCard) => void;
  onSubmitFeedbackTag: (tag: SeededFeedbackTag, cardId: string) => void;
  votedKeys: Record<string, boolean>;
  onResetCleanPreview?: () => void;
}

const SEVERITY_RANK: Record<SeverityLevel, number> = {
  CRITICAL: 0,
  HIGH: 1,
  MEDIUM: 2,
};

function friendlyCategory(cat: DiscrepancyCategory): string {
  switch (cat) {
    case 'MARGIN_BRIDGE_SPIN':
      return 'Profit Margin Spin';
    case 'WORKING_CAPITAL_STRESS':
      return 'Cash & Inventory Stretch';
    case 'REPEATED_ONE_OFF_DRIFT':
      return 'Repeated "One-Time" Excuse';
    case 'FOOTNOTE_OMISSION':
      return 'Fine-Print Risk Left Out';
    case 'GUIDANCE_WALKBACK':
      return 'Walked-Back Forecast';
    case 'RESTATEMENT_GAP':
      return 'Restated Numbers Gap';
    default:
      return String(cat).replace(/_/g, ' ');
  }
}

function friendlyAcousticMarker(m: AcousticMarker): string {
  switch (m) {
    case 'hesitation_cluster':
      return 'frequent pauses';
    case 'qualifier_stacking':
      return 'lots of "sort of" qualifiers';
    case 'evasive_pivot':
      return 'changed the subject';
    case 'pitch_shift':
      return 'tense voice shift';
    default:
      return String(m).replace(/_/g, ' ');
  }
}

function computeBarWidths(card: DiscrepancyCard): { claimPct: number; filedPct: number } {
  const numMatch = String(card.audio_claim.claimed_value_raw || '').match(/-?\d+(?:\.\d+)?/);
  const claimedNum = numMatch ? Math.abs(Number.parseFloat(numMatch[0])) : 35;
  const filedNum =
    Math.abs(Number.parseFloat(String(card.filing_reality.current_period_value ?? '65'))) || 65;
  const maxVal = Math.max(claimedNum, filedNum, 1);
  const claimPct = Math.min(92, Math.max(20, Math.round((claimedNum / maxVal) * 86)));
  const filedPct = Math.min(94, Math.max(26, Math.round((filedNum / maxVal) * 88)));
  return { claimPct, filedPct };
}

export const DiscrepancyCardList: React.FC<DiscrepancyCardListProps> = ({
  report,
  focusedCardId,
  onSelectCardEvidence,
  onPlayAudioAtSec,
  onJumpPdfPage,
  onOpenEvidenceTab,
  onSubmitFeedbackTag,
  votedKeys,
  onResetCleanPreview,
}) => {
  const [filter, setFilter] = useState<LedgerFilter>('ALL');

  const allCards = useMemo(() => {
    const raw = [...(report.discrepancy_cards || [])];
    raw.sort((a, b) => (SEVERITY_RANK[a.severity] ?? 9) - (SEVERITY_RANK[b.severity] ?? 9));
    return raw;
  }, [report.discrepancy_cards]);

  const verifiedClaims = useMemo(() => {
    const flaggedIds = new Set(allCards.map((c) => c.audio_claim.claim_id));
    return (report.all_audio_claims || []).filter((c) => !flaggedIds.has(c.claim_id));
  }, [allCards, report.all_audio_claims]);

  const visibleCards = useMemo(() => {
    if (filter === 'CRITICAL') {
      return allCards.filter((c) => c.severity === 'CRITICAL');
    }
    if (filter === 'OTHER') {
      return allCards.filter((c) => c.severity !== 'CRITICAL');
    }
    return allCards;
  }, [allCards, filter]);

  const criticalCount = allCards.filter((c) => c.severity === 'CRITICAL').length;
  const otherCount = allCards.length - criticalCount;
  const descriptor = DATASET_DESCRIPTORS[report.dataset_key] ?? DATASET_DESCRIPTORS.US_10Q;

  return (
    <section aria-label="Call vs Filing Findings">
      {/* Step 1 Signpost Header */}
      <div className="section-guide-bar">
        <div className="section-step-title">
          <span className="step-badge tabular-mono">1</span>
          <span>Click any card to hear the call &amp; jump to the exact page</span>
        </div>

        <div className="filter-links" role="tablist" aria-label="Filter Findings">
          <button
            type="button"
            data-testid="filter-severity-ALL"
            className={`filter-link ${filter === 'ALL' ? 'is-active' : ''}`}
            onClick={() => setFilter('ALL')}
          >
            Red Flags ({allCards.length})
          </button>
          {criticalCount > 0 && otherCount > 0 && (
            <button
              type="button"
              data-testid="filter-severity-CRITICAL"
              className={`filter-link ${filter === 'CRITICAL' ? 'is-active' : ''}`}
              onClick={() => setFilter('CRITICAL')}
            >
              Big Gaps ({criticalCount})
            </button>
          )}
          {verifiedClaims.length > 0 && (
            <button
              type="button"
              data-testid="filter-verified-claims"
              className={`filter-link ${filter === 'VERIFIED' ? 'is-active' : ''}`}
              onClick={() => setFilter('VERIFIED')}
            >
              Matched Report ({verifiedClaims.length})
            </button>
          )}
        </div>
      </div>

      {/* Zero-Contradiction Celebration Memoji Screen */}
      {allCards.length === 0 && filter !== 'VERIFIED' ? (
        <div style={{ marginTop: '0.4rem' }}>
          <FriendlyAnimojiState
            info={classifyFriendlyError('', 'CLEAN_REPORT')}
            primaryActionLabel={onResetCleanPreview ? 'Back to Flagged Example' : undefined}
            onPrimaryAction={onResetCleanPreview}
            secondaryActionLabel={
              verifiedClaims.length > 0 ? `See ${verifiedClaims.length} Checked Numbers` : undefined
            }
            onSecondaryAction={
              verifiedClaims.length > 0 ? () => setFilter('VERIFIED') : undefined
            }
          />
        </div>
      ) : filter === 'VERIFIED' ? (
        /* Verified Accurate Control Claims View */
        <div className="e2-cards-stack">
          {verifiedClaims.map((claim, idx) => (
            <div
              key={claim.claim_id}
              className="finding-item"
              style={{ ['--stagger' as string]: idx }}
            >
              <div className="finding-row-trigger" style={{ cursor: 'default' }}>
                <span className="finding-num tabular-mono">
                  {String(idx + 1).padStart(2, '0')}
                </span>
                <div style={{ minWidth: 0 }}>
                  <h3 className="finding-headline">
                    {claim.metric_target}: {claim.claimed_value_raw} ({claim.comparison_basis})
                  </h3>
                  <p
                    className="spoken-quote"
                    style={{ fontSize: '0.9rem', margin: '0.45rem 0 0.35rem' }}
                  >
                    &ldquo;{claim.verbatim_quote}&rdquo;
                  </p>
                  <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.45rem', fontSize: '0.75rem', color: 'var(--ink-muted)' }}>
                    <span>
                      {claim.speaker_role} at {claim.timestamp_mm_ss}
                    </span>
                    <span>·</span>
                    <span>
                      Calm tone ({Math.round(claim.vocal_hedging_score * 100)}% hesitation)
                    </span>
                    <span>·</span>
                    <button
                      type="button"
                      className="citation-pill"
                      onClick={() => onPlayAudioAtSec(claim.audio_timestamp_sec)}
                    >
                      <Play size={11} />
                      Listen ({claim.timestamp_mm_ss})
                    </button>
                  </div>
                </div>
                <span className="delta-tag delta-VERIFIED">
                  <CheckCircle2 size={12} style={{ marginRight: '4px' }} />
                  Matches Report
                </span>
              </div>
            </div>
          ))}
        </div>
      ) : (
        /* Option E2 Elevated Finding Cards with Visual Comparison Bars */
        <div className="e2-cards-stack">
          {visibleCards.map((card, idx) => {
            const isExpanded = focusedCardId === card.card_id;
            const claim = card.audio_claim;
            const reality = card.filing_reality;
            const math = card.verified_math;
            const driftCount = (card.historical_drift || []).length;
            const fullCitationBanner = `${reality.statement_or_table} · Page ${reality.page_number}`;
            const { claimPct, filedPct } = computeBarWidths(card);

            const shortBadgeText =
              card.severity === 'CRITICAL'
                ? 'Big Gap'
                : card.severity === 'HIGH'
                  ? 'Heads Up'
                  : 'Worth Noting';

            const hesitationPct = Math.round((claim.vocal_hedging_score || 0) * 100);
            const markerNotes = (claim.acoustic_markers || [])
              .map(friendlyAcousticMarker)
              .join(', ');

            return (
              <article
                key={card.card_id}
                data-testid={`discrepancy-card-${idx}`}
                className={`finding-item ${isExpanded ? 'is-selected' : ''}`}
                style={{ ['--stagger' as string]: idx }}
              >
                {/* Summary Header Button */}
                <button
                  type="button"
                  className="finding-row-trigger"
                  onClick={() => onSelectCardEvidence(card)}
                  aria-expanded={isExpanded}
                >
                  <span className="finding-num tabular-mono">
                    {String(idx + 1).padStart(2, '0')}
                  </span>

                  <div style={{ minWidth: 0 }}>
                    <h3 className="finding-headline">{card.headline}</h3>
                  </div>

                  <span className={`delta-tag delta-${card.severity} tabular-mono`}>
                    {shortBadgeText}
                  </span>
                </button>

                {/* Option E2 Visual Said-vs-Filed Comparison Bars */}
                <div className="e2-bars-box">
                  <div className="e2-bar-row">
                    <span className="e2-bar-lbl">Said on Call</span>
                    <div className="e2-bar-track">
                      <div className="e2-bar-fill is-claim" style={{ width: `${claimPct}%` }} />
                    </div>
                    <span className="e2-bar-val tabular-mono">{claim.claimed_value_raw}</span>
                  </div>
                  <div className="e2-bar-row">
                    <span className="e2-bar-lbl">Page {reality.page_number}</span>
                    <div className="e2-bar-track">
                      <div className="e2-bar-fill is-actual" style={{ width: `${filedPct}%` }} />
                    </div>
                    <span className="e2-bar-val is-actual tabular-mono">
                      {formatDecimalDisplay(reality.current_period_value)} ({reality.unit})
                    </span>
                  </div>
                </div>

                {/* Direct Audio Seek, PDF Page Jump, & Math Proof Pills */}
                <div className="finding-submeta-bar">
                  <span>{friendlyCategory(card.category)}</span>
                  <span aria-hidden="true">·</span>

                  <button
                    type="button"
                    data-testid={`seek-audio-pill-${card.card_id}`}
                    title={`Jump call audio to ${claim.timestamp_mm_ss} (${claim.audio_timestamp_sec}s)`}
                    className="inline-meta-link tabular-mono"
                    onClick={() => onPlayAudioAtSec(claim.audio_timestamp_sec, card.card_id)}
                  >
                    <Play size={10} />
                    <span>
                      {claim.speaker_role} {claim.timestamp_mm_ss}
                    </span>
                  </button>

                  <span aria-hidden="true">·</span>

                  <button
                    type="button"
                    data-testid={`jump-pdf-pill-${card.card_id}`}
                    title={`Jump statutory PDF viewer to #page=${reality.page_number}`}
                    className="inline-meta-link"
                    onClick={() => {
                      onJumpPdfPage(reality.page_number, fullCitationBanner, card.card_id);
                      onOpenEvidenceTab('pdf', card);
                    }}
                  >
                    <BookOpen size={11} />
                    <span>
                      {descriptor.filingTitle} p. {reality.page_number}
                    </span>
                  </button>

                  <span aria-hidden="true">·</span>

                  <SandboxProofInspector
                    verifiedMath={math}
                    compactInline
                    onOpenDeskProof={() => onOpenEvidenceTab('proof', card)}
                  />
                </div>

                {/* Expanded Comparison Sheet */}
                {isExpanded && (
                  <div className="finding-detail-sheet">
                    <div className="said-vs-filed-grid">
                      <div style={{ minWidth: 0 }}>
                        <div className="evidence-col-label">
                          <span>What the {claim.speaker_role} Said Out Loud</span>
                          <span className="tabular-mono">{claim.claimed_value_raw}</span>
                        </div>

                        <blockquote className="spoken-quote">
                          &ldquo;{claim.verbatim_quote}&rdquo;
                        </blockquote>

                        <div className="hesitation-note">
                          Sounded unsure:{' '}
                          <strong className="tabular-mono">{hesitationPct}%</strong>
                          {markerNotes ? ` (${markerNotes})` : ''}
                        </div>

                        <button
                          type="button"
                          className="btn-editorial"
                          style={{ height: '30px', padding: '0 0.68rem', fontSize: '0.74rem' }}
                          onClick={() => onPlayAudioAtSec(claim.audio_timestamp_sec, card.card_id)}
                        >
                          <Play size={12} />
                          Hear This Moment ({claim.timestamp_mm_ss})
                        </button>
                      </div>

                      <div style={{ minWidth: 0 }}>
                        <div className="evidence-col-label">
                          <span>What&apos;s in the Official Report</span>
                          <span
                            className="tabular-mono"
                            style={{ color: 'var(--sev-critical-text)' }}
                          >
                            Page {reality.page_number}
                          </span>
                        </div>

                        <table className="clean-kv-table statutory-table">
                          <tbody>
                            <tr>
                              <th>Line Item</th>
                              <td className="num">{reality.metric_name}</td>
                            </tr>
                            <tr>
                              <th>This Period ({reality.unit})</th>
                              <td className="tabular-mono num">
                                {formatDecimalDisplay(reality.current_period_value)}
                              </td>
                            </tr>
                            <tr>
                              <th>Last Period ({reality.comparison_basis})</th>
                              <td className="tabular-mono num">
                                {formatDecimalDisplay(reality.prior_period_value)}
                              </td>
                            </tr>
                            <tr>
                              <th>Real Change</th>
                              <td
                                className="tabular-mono num"
                                style={{ color: 'var(--sev-critical-text)' }}
                              >
                                {formatSignedBps(math.computed_bps_delta)} (
                                {formatSignedPct(math.computed_pct_delta)})
                              </td>
                            </tr>
                          </tbody>
                        </table>

                        {(reality.footnote_ref || reality.footnote_disclosure_risk) && (
                          <div
                            style={{
                              marginTop: '0.55rem',
                              fontSize: '0.74rem',
                              color: 'var(--ink-secondary)',
                              lineHeight: 1.45,
                            }}
                          >
                            {reality.footnote_ref && (
                              <strong style={{ color: 'var(--ink-primary)' }}>
                                {reality.footnote_ref}:{' '}
                              </strong>
                            )}
                            {reality.footnote_disclosure_risk}
                          </div>
                        )}
                      </div>
                    </div>

                    <p className="plain-explanation">{card.forensic_analysis}</p>

                    <div className="finding-actions-footer">
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.45rem' }}>
                        <button
                          type="button"
                          className="citation-pill"
                          onClick={() => {
                            onJumpPdfPage(reality.page_number, fullCitationBanner, card.card_id);
                            onOpenEvidenceTab('pdf', card);
                          }}
                        >
                          <BookOpen size={12} />
                          Open Report Page {reality.page_number}
                          <ArrowRight size={11} />
                        </button>

                        {driftCount > 0 && (
                          <button
                            type="button"
                            className="citation-pill"
                            onClick={() => onOpenEvidenceTab('history', card)}
                          >
                            <History size={12} />
                            Past Quarters ({driftCount})
                          </button>
                        )}
                      </div>

                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
                        {FEEDBACK_TAGS_SEEDED.map((tag) => {
                          const count = report.feedback_counts?.[tag] ?? 0;
                          const voteKey = `${report.audit_id}:${card.card_id}:${tag}`;
                          const hasVoted = Boolean(votedKeys[voteKey]);
                          const tagSlug = tag.toLowerCase().replace(/\s+/g, '-');

                          return (
                            <button
                              key={tag}
                              type="button"
                              data-testid={`feedback-tag-${idx}-${tagSlug}`}
                              className={`feedback-tag-btn ${hasVoted ? 'is-voted' : ''}`}
                              onClick={() => onSubmitFeedbackTag(tag, card.card_id)}
                              title="Rate the clarity of this finding"
                            >
                              <ThumbsUp size={10} />
                              <span>{tag}</span>
                              {count > 0 && (
                                <span className="tabular-mono" style={{ fontWeight: 600 }}>
                                  {count}
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
};
