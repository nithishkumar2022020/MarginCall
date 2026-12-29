import React, { useEffect, useMemo, useState } from 'react';
import { Check, FileText, ShieldCheck } from 'lucide-react';
import {
  DATASET_DESCRIPTORS,
  formatMmSs,
  type InFlightAuditTarget,
  type PipelineStageEvent,
  type PipelineStageName,
} from '../types/vericall';

export type LiveAuditTargetInfo = InFlightAuditTarget;

export interface LiveAuditLoadingStudioProps {
  target: LiveAuditTargetInfo;
  events: PipelineStageEvent[];
}

type StepVisualState = 'COMPLETED' | 'RUNNING' | 'PENDING';

interface StudioStageSpec {
  id: string;
  stepNum: string;
  label: string;
  stages: PipelineStageName[];
}

const STUDIO_STAGE_RAIL: readonly StudioStageSpec[] = [
  {
    id: 'security',
    stepNum: '01',
    label: 'Security Screen',
    stages: ['SECURITY_SCREEN'],
  },
  {
    id: 'extraction',
    stepNum: '02',
    label: 'Audio & PDF Extraction',
    stages: ['FANOUT_EXTRACTION'],
  },
  {
    id: 'drift',
    stepNum: '03',
    label: 'Historical Drift',
    stages: ['EXTRACTION_BARRIER'],
  },
  {
    id: 'math',
    stepNum: '04',
    label: 'Python Decimal Math',
    stages: ['A2A_MATH_SANDBOX'],
  },
  {
    id: 'synthesis',
    stepNum: '05',
    label: 'Forensic Synthesis',
    stages: ['FORENSIC_SYNTHESIS'],
  },
  {
    id: 'seal',
    stepNum: '06',
    label: 'Critic & SHA-256 Seal',
    stages: ['CRITIC_AUDIT', 'SEALED'],
  },
];

const SKELETON_CHECK_CARDS: ReadonlyArray<{
  index: string;
  metric: string;
  detailPrefix: string;
  leftWidth: string;
  rightWidth: string;
}> = [
  {
    index: '01',
    metric: 'Revenue & Segment Growth',
    detailPrefix: 'Reconciling spoken top-line figures against statutory income tables',
    leftWidth: '82%',
    rightWidth: '82%',
  },
  {
    index: '02',
    metric: 'Gross & Operating Margins',
    detailPrefix: 'Computing exact basis-point change in isolated Python Decimal verifier',
    leftWidth: '74%',
    rightWidth: '76%',
  },
  {
    index: '03',
    metric: 'Operating Income & Cash Flow',
    detailPrefix: 'Cross-checking GAAP vs. Non-GAAP bridges and operating cash conversion',
    leftWidth: '68%',
    rightWidth: '70%',
  },
  {
    index: '04',
    metric: 'Accounting Footnotes & Guidance',
    detailPrefix: 'Scanning footnote commitments and multi-quarter transcript alignment',
    leftWidth: '78%',
    rightWidth: '78%',
  },
];

function computeStageRailStates(events: PipelineStageEvent[]): {
  states: StepVisualState[];
  activeDetail: string | null;
} {
  if (!events || events.length === 0) {
    return {
      states: ['RUNNING', 'PENDING', 'PENDING', 'PENDING', 'PENDING', 'PENDING'],
      activeDetail: null,
    };
  }

  const eventByStage = new Map<PipelineStageName, PipelineStageEvent>();
  for (const evt of events) {
    eventByStage.set(evt.stage, evt);
  }

  const rawStates: StepVisualState[] = STUDIO_STAGE_RAIL.map((spec) => {
    if (spec.id === 'seal') {
      const criticEvt = eventByStage.get('CRITIC_AUDIT');
      const sealedEvt = eventByStage.get('SEALED');
      if (sealedEvt?.status === 'COMPLETED') {
        return 'COMPLETED';
      }
      if (
        criticEvt?.status === 'RUNNING' ||
        criticEvt?.status === 'RETRYING' ||
        criticEvt?.status === 'COMPLETED' ||
        sealedEvt?.status === 'RUNNING'
      ) {
        return 'RUNNING';
      }
      return 'PENDING';
    }

    const evt = eventByStage.get(spec.stages[0]);
    if (!evt) return 'PENDING';
    if (evt.status === 'COMPLETED') return 'COMPLETED';
    if (evt.status === 'RUNNING' || evt.status === 'RETRYING') return 'RUNNING';
    return 'PENDING';
  });

  // Enforce smooth monotonic progression so completed/running downstream steps complete prior steps
  let highestActiveIdx = -1;
  let highestCompletedIdx = -1;
  for (let i = 0; i < rawStates.length; i += 1) {
    if (rawStates[i] === 'RUNNING') {
      highestActiveIdx = i;
    } else if (rawStates[i] === 'COMPLETED') {
      highestCompletedIdx = i;
    }
  }

  const frontierIdx = Math.max(highestActiveIdx, highestCompletedIdx);
  const normalized: StepVisualState[] = rawStates.map((st, idx) => {
    if (idx < frontierIdx) {
      return 'COMPLETED';
    }
    return st;
  });

  if (!normalized.includes('RUNNING')) {
    const firstPending = normalized.indexOf('PENDING');
    if (firstPending >= 0) {
      normalized[firstPending] = 'RUNNING';
    } else {
      normalized[normalized.length - 1] = 'RUNNING';
    }
  }

  let latestDetail: string | null = null;
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const d = events[i]?.detail?.trim();
    if (d) {
      latestDetail = d;
      break;
    }
  }

  return { states: normalized, activeDetail: latestDetail };
}

export const LiveAuditLoadingStudio: React.FC<LiveAuditLoadingStudioProps> = ({
  target,
  events,
}) => {
  const [elapsedMs, setElapsedMs] = useState<number>(() =>
    Math.max(0, Date.now() - (target.startedAtMs || Date.now())),
  );

  useEffect(() => {
    const originMs = target.startedAtMs || Date.now();
    setElapsedMs(Math.max(0, Date.now() - originMs));
    const timer = window.setInterval(() => {
      setElapsedMs(Math.max(0, Date.now() - originMs));
    }, 100);
    return () => window.clearInterval(timer);
  }, [target.startedAtMs, target.ticker]);

  const descriptor =
    DATASET_DESCRIPTORS[target.datasetKey] ?? DATASET_DESCRIPTORS.US_10Q;

  const { states, activeDetail } = useMemo(
    () => computeStageRailStates(events),
    [events],
  );

  const elapsedSecTenths = (elapsedMs / 1000).toFixed(1);
  const elapsedMmSs = formatMmSs(Math.floor(elapsedMs / 1000));
  const completedCount = states.filter((s) => s === 'COMPLETED').length;

  return (
    <section
      data-testid="live-audit-loading-studio"
      className="ev2-loading-studio"
      aria-label={`Live Verification Studio for ${target.companyName}`}
      aria-busy="true"
    >
      {/* 1. Crisp Institutional Frosted Header for Active In-Flight Company */}
      <div className="ev2-loading-hero">
        <div className="ev2-loading-hero-main">
          <div className="ev2-hero-eyebrow">
            <span
              className="ev2-loading-status-pill"
              data-testid="live-audit-status-pill"
            >
              <span className="ev2-loading-pulse-dot" aria-hidden="true" />
              <span>Cross-Examining Official Filing &amp; Call Audio</span>
            </span>
            <span className="ev2-status-chip tabular-mono">{target.ticker}</span>
            <span aria-hidden="true">·</span>
            <span>{target.fiscalPeriod}</span>
            <span aria-hidden="true">·</span>
            <span>
              {descriptor.filingTitle} ({descriptor.currencyHint})
            </span>
          </div>

          <h2 className="ev2-hero-title sheet-panel-title">
            {target.companyName}
          </h2>

          <p className="ev2-hero-verdict">
            {activeDetail ||
              `Extracting spoken executive claims for ${target.companyName} (${target.ticker}) and verifying every reported figure against ${descriptor.filingTitle} tables and footnotes in isolated Python Decimal math.`}
          </p>
        </div>

        <div className="ev2-loading-timer-box">
          <span className="ev2-loading-timer-label">Live Verification Elapsed</span>
          <div
            className="ev2-loading-timer-readout tabular-mono"
            data-testid="live-audit-elapsed-timer"
          >
            {elapsedMmSs} · {elapsedSecTenths}s
          </div>
          <span className="ev2-loading-timer-sub tabular-mono">
            {completedCount}/6 stages ·{' '}
            {target.mode === 'fast' ? 'Fast Margin Pass' : 'Full Footnote Pass'}
          </span>
        </div>
      </div>

      {/* 2. 6-Step Visual Verification Stage Rail */}
      <div
        className="ev2-loading-stage-rail"
        role="list"
        aria-label="Six-step verification pipeline progress"
      >
        {STUDIO_STAGE_RAIL.map((step, idx) => {
          const st = states[idx] ?? 'PENDING';
          return (
            <div
              key={step.id}
              role="listitem"
              data-testid={`loading-stage-${step.id}`}
              data-stage-status={st}
              className={`ev2-loading-stage-step is-${st.toLowerCase()}`}
            >
              <div className="ev2-loading-stage-top">
                <span className="ev2-loading-stage-icon" aria-hidden="true">
                  {st === 'COMPLETED' ? (
                    <Check size={12} strokeWidth={2.75} />
                  ) : st === 'RUNNING' ? (
                    <span
                      className="e2-spinner"
                      style={{ width: '12px', height: '12px' }}
                    />
                  ) : (
                    <span className="tabular-mono" style={{ fontSize: '10px' }}>
                      {step.stepNum}
                    </span>
                  )}
                </span>
                <span className="ev2-loading-stage-state tabular-mono">
                  {st === 'COMPLETED' ? '✓ Done' : st === 'RUNNING' ? 'Active' : 'Queued'}
                </span>
              </div>
              <div className="ev2-loading-stage-label">{step.label}</div>
            </div>
          );
        })}
      </div>

      {/* 3. Section Caption + 2×2 Editorial Shimmer Skeleton Grid (Zero Stale Data, Zero Layout Shift) */}
      <div className="ev2-section-bar" style={{ marginTop: '14px' }}>
        <span
          style={{
            fontWeight: 600,
            color: 'var(--ink-secondary)',
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
          }}
        >
          <FileText size={13} aria-hidden="true" />
          <span>
            Checking Revenue, Gross Margin, Operating Income, &amp; Footnotes for{' '}
            {target.ticker}…
          </span>
        </span>
        <span
          className="tabular-mono"
          style={{
            fontSize: '11.5px',
            color: 'var(--ink-muted)',
            display: 'inline-flex',
            alignItems: 'center',
            gap: '5px',
          }}
        >
          <ShieldCheck size={13} aria-hidden="true" />
          <span>Zero-Trust SHA-256 Receipt Generation</span>
        </span>
      </div>

      <div className="ev2-cards-grid" data-testid="live-audit-skeleton-grid">
        {SKELETON_CHECK_CARDS.map((item, idx) => (
          <article
            key={item.index}
            className="ev2-card ev2-loading-skeleton-card"
            style={{ ['--stagger' as string]: idx }}
          >
            <div>
              <div className="ev2-card-head">
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '7px',
                    minWidth: 0,
                  }}
                >
                  <span className="ev2-delta-stamp tabular-mono">CHECKING</span>
                  <span className="ev2-metric-name">
                    {item.index} · {item.metric}
                  </span>
                </div>
                <span className="ev2-status-chip tabular-mono">{target.ticker}</span>
              </div>

              <p className="ev2-loading-skeleton-desc">
                {item.detailPrefix} ({target.fiscalPeriod})…
              </p>

              <div className="ev2-bars-box" aria-hidden="true">
                <div className="ev2-bar-row">
                  <span className="ev2-bar-lbl">Said on Call</span>
                  <div className="ev2-bar-track">
                    <div
                      className="ev2-shimmer-fill"
                      style={{ width: item.leftWidth }}
                    />
                  </div>
                  <span className="ev2-shimmer-pill" />
                </div>
                <div className="ev2-bar-row">
                  <span className="ev2-bar-lbl">Official PDF</span>
                  <div className="ev2-bar-track">
                    <div
                      className="ev2-shimmer-fill"
                      style={{ width: item.rightWidth }}
                    />
                  </div>
                  <span className="ev2-shimmer-pill" />
                </div>
              </div>
            </div>

            <div className="ev2-card-foot">
              <span>Cross-referencing {descriptor.filingTitle} line items</span>
              <span className="tabular-mono">Decimal Sandbox</span>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
};

export default LiveAuditLoadingStudio;
