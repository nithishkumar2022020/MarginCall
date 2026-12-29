import React, { useMemo, useState } from 'react';
import { ArrowDown, CheckCircle2, Play } from 'lucide-react';
import {
  DATASET_DESCRIPTORS,
  formatDecimalDisplay,
  formatSignedBps,
  formatSignedPct,
  formatUnitDisplay,
  type AcousticMarker,
  type AuditReport,
  type DensityMode,
  type DiscrepancyCard,
  type SeverityLevel,
} from '../types/vericall';
import { classifyFriendlyError, FriendlyAnimojiState } from './FriendlyAnimojiState';
import { SandboxProofInspector } from './SandboxProofInspector';

export type EvidenceDeskTab = 'filing' | 'pdf' | 'history' | 'proof';
type LedgerFilter = 'ALL' | 'CRITICAL' | 'VERIFIED';

interface DiscrepancyCardListProps {
  report: AuditReport;
  density: DensityMode;
  onChangeDensity: (density: DensityMode) => void;
  focusedCardId: string | null;
  onSelectCardEvidence: (
    card: DiscrepancyCard,
    targetTab?: EvidenceDeskTab,
    scrollToProof?: boolean,
  ) => void;
  onPlayAudioAtSec: (
    seconds: number,
    cardId?: string,
    options?: { autoplay?: boolean; scrollToProof?: boolean },
  ) => void;
  onJumpPdfPage: (page: number, citationLabel: string, cardId: string) => void;
  onOpenEvidenceTab: (tab: EvidenceDeskTab, card: DiscrepancyCard) => void;
  onScrollToProofSheet?: () => void;
  onResetCleanPreview?: () => void;
}

const SEVERITY_RANK: Record<SeverityLevel, number> = {
  CRITICAL: 0,
  HIGH: 1,
  MEDIUM: 2,
};

function friendlyAcousticMarker(m?: AcousticMarker): string {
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
      return m ? String(m).replace(/_/g, ' ') : '';
  }
}

function formatForensicDeltaStamp(card: DiscrepancyCard): string {
  const ratios = card.verified_math.forensic_ratios || {};
  const overstatementStr = ratios.bps_expansion_overstatement;
  if (overstatementStr) {
    const overNum = Number.parseFloat(String(overstatementStr));
    if (Number.isFinite(overNum) && Math.abs(overNum) > 0) {
      return `-${Math.abs(Math.round(overNum))} bps vs claim`;
    }
  }

  const bpsRaw = Number.parseFloat(String(card.verified_math.computed_bps_delta ?? '0'));
  const pctRaw = Number.parseFloat(String(card.verified_math.computed_pct_delta ?? '0'));
  const unitLower = String(card.filing_reality.unit || '').toLowerCase();

  const claimedBpsMatch = String(card.audio_claim.claimed_value_raw || '').match(
    /([+-]?\s*\d+(?:\.\d+)?)\s*(?:bps|basis points)/i,
  );
  if (claimedBpsMatch && Number.isFinite(bpsRaw)) {
    const claimedBps = Number.parseFloat(claimedBpsMatch[1].replace(/\s+/g, ''));
    if (Number.isFinite(claimedBps) && Math.abs(bpsRaw - claimedBps) >= 10) {
      const diffVsClaim = Math.round(bpsRaw - claimedBps);
      return `${diffVsClaim > 0 ? '+' : ''}${diffVsClaim} bps vs claim`;
    }
  }

  if (
    Number.isFinite(bpsRaw) &&
    Math.abs(bpsRaw) > 0 &&
    (unitLower.includes('%') || unitLower.includes('pct') || Math.abs(bpsRaw) <= 2500)
  ) {
    if (bpsRaw < 0) {
      return `${formatSignedBps(card.verified_math.computed_bps_delta)} YoY`;
    }
    return `Actual ${formatSignedBps(card.verified_math.computed_bps_delta)}`;
  }
  if (Number.isFinite(pctRaw) && Math.abs(pctRaw) > 0) {
    return `${formatSignedPct(card.verified_math.computed_pct_delta)} YoY`;
  }
  return `Page ${card.filing_reality.page_number}`;
}

function computeBarWidths(card: DiscrepancyCard): { claimPct: number; filedPct: number } {
  const numMatch = String(card.audio_claim.claimed_value_raw || '').match(/-?\d+(?:\.\d+)?/);
  const claimedNum = numMatch ? Math.abs(Number.parseFloat(numMatch[0])) : 35;
  const filedNum =
    Math.abs(Number.parseFloat(String(card.filing_reality.current_period_value ?? '65'))) || 65;
  const maxVal = Math.max(claimedNum, filedNum, 1);
  const claimPct = Math.min(92, Math.max(22, Math.round((claimedNum / maxVal) * 86)));
  const filedPct = Math.min(96, Math.max(30, Math.round((filedNum / maxVal) * 90)));
  return { claimPct, filedPct };
}

export const DiscrepancyCardList: React.FC<DiscrepancyCardListProps> = ({
  report,
  density,
  onChangeDensity,
  focusedCardId,
  onSelectCardEvidence,
  onPlayAudioAtSec,
  onJumpPdfPage,
  onOpenEvidenceTab,
  onScrollToProofSheet,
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
    return allCards;
  }, [allCards, filter]);

  const criticalCount = allCards.filter((c) => c.severity === 'CRITICAL').length;
  const otherCount = allCards.length - criticalCount;
  const descriptor = DATASET_DESCRIPTORS[report.dataset_key] ?? DATASET_DESCRIPTORS.US_10Q;

  return (
    <section aria-label="Call vs Filing Findings">
      {/* Option E v2 Section Bar */}
      <div className="ev2-section-bar">
        <span style={{ fontWeight: 600, color: 'var(--ink-secondary)' }}>
          What They Said on the Call vs. What&apos;s Actually in the Report
        </span>

        <div className="ev2-section-controls">
          <div className="filter-links" role="tablist" aria-label="Filter Findings">
            <button
              type="button"
              data-testid="filter-severity-ALL"
              className={`filter-link ${filter === 'ALL' ? 'is-active' : ''}`}
              onClick={() => setFilter('ALL')}
            >
              {allCards.length} Red Flags Found ({descriptor.currencyHint})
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

          <div className="density-inline-switch" role="group" aria-label="Reading density">
            <button
              type="button"
              data-testid="density-comfortable"
              className={`density-switch-btn ${density === 'comfortable' ? 'is-active' : ''}`}
              onClick={() => onChangeDensity('comfortable')}
            >
              Comfortable
            </button>
            <button
              type="button"
              data-testid="density-compact"
              className={`density-switch-btn ${density === 'compact' ? 'is-active' : ''}`}
              onClick={() => onChangeDensity('compact')}
            >
              Compact
            </button>
          </div>
        </div>
      </div>

      {/* Zero-Contradiction Celebration Memoji Screen */}
      {allCards.length === 0 && filter !== 'VERIFIED' ? (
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
      ) : filter === 'VERIFIED' ? (
        /* Verified Accurate Control Claims 2-Column Grid */
        <div className="ev2-cards-grid">
          {verifiedClaims.map((claim, idx) => (
            <article
              key={claim.claim_id}
              className="ev2-card finding-item"
              style={{ ['--stagger' as string]: idx, cursor: 'default' }}
            >
              <div>
                <div className="ev2-card-head">
                  <div style={{ display: 'flex', alignItems: 'center', gap: '7px', minWidth: 0 }}>
                    <span className="ev2-sev-badge sev-VERIFIED delta-VERIFIED">
                      <CheckCircle2 size={11} style={{ marginRight: '3px' }} />
                      MATCHES REPORT
                    </span>
                    <span className="ev2-metric-name">{claim.metric_target}</span>
                  </div>
                  <button
                    type="button"
                    className="ev2-time-pill tabular-mono"
                    onClick={() => onPlayAudioAtSec(claim.audio_timestamp_sec)}
                  >
                    {claim.speaker_role} · {claim.timestamp_mm_ss}
                  </button>
                </div>

                <h3 className="ev2-card-title finding-headline">
                  Said {claim.claimed_value_raw} ({claim.comparison_basis}) on the call — matches the official report.
                </h3>

                <div className="ev2-bars-box">
                  <div className="ev2-bar-row">
                    <span className="ev2-bar-lbl">Said on Call</span>
                    <div className="ev2-bar-track">
                      <div className="ev2-bar-fill is-ok" style={{ width: '82%' }} />
                    </div>
                    <span className="ev2-bar-val tabular-mono">{claim.claimed_value_raw}</span>
                  </div>
                  <div className="ev2-bar-row">
                    <span className="ev2-bar-lbl">In Report</span>
                    <div className="ev2-bar-track">
                      <div className="ev2-bar-fill is-ok" style={{ width: '82%' }} />
                    </div>
                    <span
                      className="ev2-bar-val tabular-mono"
                      style={{ color: 'var(--verified-text)' }}
                    >
                      {claim.claimed_value_raw}
                    </span>
                  </div>
                </div>
              </div>

              <div className="ev2-card-foot">
                <span>
                  Calm tone ({Math.round((claim.vocal_hedging_score || 0) * 100)}% hesitation)
                </span>
                <span style={{ color: 'var(--verified-text)', fontWeight: 600 }}>
                  Verified Accurate
                </span>
              </div>
            </article>
          ))}
        </div>
      ) : (
        /* Option E v2 2×2 Compact Finding Cards Grid */
        <div className="ev2-cards-grid">
          {visibleCards.map((card, idx) => {
            const isSelected = focusedCardId === card.card_id;
            const claim = card.audio_claim;
            const reality = card.filing_reality;
            const math = card.verified_math;
            const fullCitationBanner = `${reality.statement_or_table} · Page ${reality.page_number}`;
            const { claimPct, filedPct } = computeBarWidths(card);

            const badgeLabel =
              card.severity === 'CRITICAL'
                ? 'BIG GAP'
                : card.severity === 'HIGH'
                  ? 'HEADS UP'
                  : 'WORTH NOTING';

            const hesitationPct = Math.round((claim.vocal_hedging_score || 0) * 100);
            const firstMarker = friendlyAcousticMarker(claim.acoustic_markers?.[0]);

            return (
              <article
                key={card.card_id}
                data-testid={`discrepancy-card-${idx}`}
                className={`ev2-card finding-item ${isSelected ? 'is-selected' : ''}`}
                style={{ ['--stagger' as string]: idx }}
                onClick={() => onSelectCardEvidence(card)}
              >
                <div>
                  {/* Card Head: Badge + Metric Name + Timestamp Audio Seek Pill */}
                  <div className="ev2-card-head">
                    <button
                      type="button"
                      className="finding-row-trigger"
                      aria-expanded={isSelected}
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelectCardEvidence(card);
                      }}
                    >
                      <span
                        className={`ev2-sev-badge delta-tag sev-${card.severity} delta-${card.severity}`}
                      >
                        {badgeLabel}
                      </span>
                      <span className="ev2-delta-stamp tabular-mono">
                        {formatForensicDeltaStamp(card)}
                      </span>
                      <span className="ev2-metric-name">
                        {String(idx + 1).padStart(2, '0')} · {card.metric_name}
                      </span>
                    </button>

                    <button
                      type="button"
                      data-testid={`seek-audio-pill-${card.card_id}`}
                      title={`Jump call audio to ${claim.timestamp_mm_ss} (${claim.audio_timestamp_sec}s)`}
                      className="ev2-time-pill tabular-mono"
                      onClick={(e) => {
                        e.stopPropagation();
                        onPlayAudioAtSec(claim.audio_timestamp_sec, card.card_id, {
                          autoplay: true,
                          scrollToProof: true,
                        });
                      }}
                    >
                      <Play size={10} />
                      <span>
                        {claim.speaker_role} · {claim.timestamp_mm_ss}
                      </span>
                    </button>
                  </div>

                  {/* Card Headline */}
                  <h3 className="ev2-card-title finding-headline">{card.headline}</h3>

                  {/* Said on Call vs Page N Horizontal Comparison Bars */}
                  <div className="ev2-bars-box">
                    <div className="ev2-bar-row">
                      <span className="ev2-bar-lbl">Said on Call</span>
                      <div className="ev2-bar-track">
                        <div
                          className="ev2-bar-fill is-claim"
                          style={{ ['--target-w' as string]: `${claimPct}%` }}
                        />
                      </div>
                      <span
                        className="ev2-bar-val tabular-mono"
                        title={claim.claimed_value_raw}
                      >
                        {claim.claimed_value_raw}
                      </span>
                    </div>

                    <div className="ev2-bar-row">
                      <span className="ev2-bar-lbl">Page {reality.page_number}</span>
                      <div className="ev2-bar-track">
                        <div
                          className="ev2-bar-fill is-actual"
                          style={{ ['--target-w' as string]: `${filedPct}%` }}
                        />
                      </div>
                      <span className="ev2-bar-val is-actual tabular-mono">
                        {formatDecimalDisplay(reality.current_period_value)} (
                        {formatUnitDisplay(reality.unit)})
                      </span>
                    </div>
                  </div>
                </div>

                {/* Card Footer: Hesitation + Inline Math Proof Toggle + See Page Proof Cue */}
                <div>
                  <div className="ev2-card-foot">
                    <div className="ev2-card-foot-left">
                      <span>
                        Sounded unsure:{' '}
                        <strong
                          className="tabular-mono"
                          style={{ color: 'var(--ink-primary)' }}
                        >
                          {hesitationPct}%
                        </strong>
                        {firstMarker ? ` (${firstMarker})` : ''}
                      </span>

                      <span
                        className="ev2-proof-inline-slot"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <SandboxProofInspector
                          verifiedMath={math}
                          compactInline
                          onOpenDeskProof={() => onOpenEvidenceTab('proof', card)}
                        />
                      </span>
                    </div>

                    <button
                      type="button"
                      data-testid={`jump-pdf-pill-${card.card_id}`}
                      title={`Jump statutory PDF viewer to #page=${reality.page_number}`}
                      className="ev2-inspect-cue"
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelectCardEvidence(card);
                        onJumpPdfPage(reality.page_number, fullCitationBanner, card.card_id);
                      }}
                    >
                      See Page {reality.page_number} Proof →
                    </button>
                  </div>

                  {isSelected && (
                    <button
                      type="button"
                      className="finding-detail-sheet ev2-selected-cue"
                      onClick={(e) => {
                        e.stopPropagation();
                        onScrollToProofSheet?.();
                      }}
                    >
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                        Inspect in Side-by-Side Proof below
                        <ArrowDown size={11} />
                      </span>
                      <span className="tabular-mono">Page {reality.page_number}</span>
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
};
