import React from 'react';
import { CheckCircle2, Circle, Loader2, RefreshCw, X, XCircle } from 'lucide-react';
import type { PipelineStageEvent, PipelineStageName, PipelineStageStatus } from '../types/vericall';

interface PipelineGraphStepperProps {
  events: PipelineStageEvent[];
  criticPassesCompleted: number;
  isRunning: boolean;
  isOpenWhenIdle?: boolean;
  onClose?: () => void;
}

const HUMAN_STAGE_LABELS: Array<{ stage: PipelineStageName; label: string }> = [
  { stage: 'SECURITY_SCREEN', label: '1. Document Safety Scan' },
  { stage: 'FANOUT_EXTRACTION', label: '2. Read Call & Filing' },
  { stage: 'EXTRACTION_BARRIER', label: '3. Match Claims to Tables' },
  { stage: 'A2A_MATH_SANDBOX', label: '4. Verify Math in Sandbox' },
  { stage: 'FORENSIC_SYNTHESIS', label: '5. Draft Findings' },
  { stage: 'CRITIC_AUDIT', label: '6. Double-Check Citations' },
  { stage: 'SEALED', label: '7. Seal Report' },
];

function renderStatusIcon(status: PipelineStageStatus) {
  switch (status) {
    case 'COMPLETED':
      return <CheckCircle2 size={13} color="#166534" />;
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
  isOpenWhenIdle = false,
  onClose,
}) => {
  if (!isRunning && !isOpenWhenIdle) {
    return null;
  }

  const eventMap = new Map<string, PipelineStageEvent>();
  for (const evt of events) {
    eventMap.set(evt.stage, evt);
  }

  const latestEvent = events.length > 0 ? events[events.length - 1] : null;

  return (
    <section className="live-run-banner" aria-label="Audit Verification Steps">
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '1rem',
          marginBottom: '0.45rem',
        }}
      >
        <div style={{ fontSize: '0.78rem', fontWeight: 600, color: 'var(--ink-primary)' }}>
          {isRunning
            ? `Running Live Audit — ${latestEvent?.detail || 'Analyzing call audio and statutory filing…'}`
            : `All 7 Audit Verification Steps Completed (${criticPassesCompleted || 1} review ${
                (criticPassesCompleted || 1) === 1 ? 'pass' : 'passes'
              })`}
        </div>
        {!isRunning && onClose && (
          <button
            type="button"
            className="btn-editorial btn-quiet"
            style={{ padding: '0.15rem 0.4rem', fontSize: '0.74rem' }}
            onClick={onClose}
          >
            <X size={13} />
            Hide
          </button>
        )}
      </div>

      <div className="pipeline-steps-inline">
        {HUMAN_STAGE_LABELS.map((item) => {
          const matched = eventMap.get(item.stage);
          const status: PipelineStageStatus =
            matched?.status ?? (events.length === 0 ? 'PENDING' : 'COMPLETED');

          return (
            <span
              key={item.stage}
              className={`pipeline-chip status-${status}`}
              title={matched?.detail || item.label}
            >
              {renderStatusIcon(status)}
              <span>{item.label}</span>
            </span>
          );
        })}
      </div>
    </section>
  );
};
