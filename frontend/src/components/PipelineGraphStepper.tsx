import React from 'react';
import { CheckCircle2, Circle, Loader2, RefreshCw, XCircle } from 'lucide-react';
import {
  PIPELINE_STAGE_META,
  type PipelineStageEvent,
  type PipelineStageStatus,
} from '../types/vericall';

interface PipelineGraphStepperProps {
  events: PipelineStageEvent[];
  criticPassesCompleted: number;
  isRunning: boolean;
}

function renderStatusIcon(status: PipelineStageStatus) {
  switch (status) {
    case 'COMPLETED':
      return <CheckCircle2 size={13} color="#15803d" />;
    case 'RUNNING':
      return <Loader2 size={13} color="#1c1917" />;
    case 'RETRYING':
      return <RefreshCw size={13} color="#92400e" />;
    case 'FAILED':
      return <XCircle size={13} color="#991b1b" />;
    default:
      return <Circle size={12} color="#a8a29e" />;
  }
}

export const PipelineGraphStepper: React.FC<PipelineGraphStepperProps> = ({
  events,
  criticPassesCompleted,
  isRunning,
}) => {
  const eventMap = new Map<string, PipelineStageEvent>();
  for (const evt of events) {
    eventMap.set(evt.stage, evt);
  }

  const latestEvent = events.length > 0 ? events[events.length - 1] : null;
  const criticEvent = eventMap.get('CRITIC_AUDIT');
  const displayPass = Math.max(
    1,
    criticEvent?.critic_pass || criticPassesCompleted || 1,
  );

  return (
    <section
      className="pipeline-stepper-bar"
      aria-label="ADK 2.x Forensic Execution Pipeline"
    >
      <div className="pipeline-stepper-inner">
        <div className="pipeline-nodes-track">
          {PIPELINE_STAGE_META.map((meta, idx) => {
            const matched = eventMap.get(meta.stage);
            const status: PipelineStageStatus =
              matched?.status ?? (events.length === 0 ? 'PENDING' : 'COMPLETED');

            const labelTitle =
              meta.stage === 'FANOUT_EXTRACTION'
                ? 'FANOUT_EXTRACTION (3x Neon)'
                : meta.stage === 'A2A_MATH_SANDBOX'
                  ? 'A2A_MATH_SANDBOX (Private Cloud Run)'
                  : meta.stage === 'CRITIC_AUDIT'
                    ? `CRITIC_AUDIT (Pass ${displayPass})`
                    : meta.shortTitle;

            return (
              <React.Fragment key={meta.stage}>
                <div
                  className={`pipeline-node status-${status}`}
                  title={matched?.detail || meta.subtitle}
                >
                  {renderStatusIcon(status)}
                  <div>
                    <div className="pipeline-node-title">{labelTitle}</div>
                    <div className="pipeline-node-sub">{meta.subtitle}</div>
                  </div>
                </div>
                {idx < PIPELINE_STAGE_META.length - 1 && (
                  <span className="pipeline-connector" aria-hidden="true">
                    →
                  </span>
                )}
              </React.Fragment>
            );
          })}
        </div>

        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '0.5rem',
            fontSize: '0.72rem',
            color: 'var(--text-secondary)',
          }}
        >
          <span className="tabular-mono">
            {isRunning ? 'LIVE STREAM · ' : 'LEDGER TRACE · '}
            {latestEvent
              ? `${latestEvent.stage}: ${latestEvent.detail}`
              : 'Ready for multi-agent forensic cross-examination'}
          </span>
          <span className="tabular-mono">
            Bounded Critique Passes: {displayPass} · Non-Repudiation: SHA-256 Decimal
          </span>
        </div>
      </div>
    </section>
  );
};
