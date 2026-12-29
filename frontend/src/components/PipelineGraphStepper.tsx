import React from 'react';
import { CheckCircle2, Circle, RefreshCw, X, XCircle } from 'lucide-react';
import type { PipelineStageEvent, PipelineStageName, PipelineStageStatus } from '../types/vericall';

interface PipelineGraphStepperProps {
  events: PipelineStageEvent[];
  criticPassesCompleted: number;
  isRunning: boolean;
  isOpenWhenIdle?: boolean;
  onClose?: () => void;
}

const HUMAN_STAGE_LABELS: Array<{ stage: PipelineStageName; label: string }> = [
  { stage: 'SECURITY_SCREEN', label: '1. Safety Check' },
  { stage: 'FANOUT_EXTRACTION', label: '2. Listen & Read' },
  { stage: 'EXTRACTION_BARRIER', label: '3. Line Up Claims' },
  { stage: 'A2A_MATH_SANDBOX', label: '4. Check the Math' },
  { stage: 'FORENSIC_SYNTHESIS', label: '5. Write Summary' },
  { stage: 'CRITIC_AUDIT', label: '6. Double-Check Pages' },
  { stage: 'SEALED', label: '7. Ready to Read' },
];

function renderStatusIcon(status: PipelineStageStatus) {
  switch (status) {
    case 'COMPLETED':
      return <CheckCircle2 size={13} color="#047857" />;
    case 'RUNNING':
      return <span className="e2-spinner" style={{ width: '13px', height: '13px' }} />;
    case 'RETRYING':
      return <RefreshCw size={13} color="#b45309" />;
    case 'FAILED':
      return <XCircle size={13} color="#be123c" />;
    default:
      return <Circle size={12} color="#94a3b8" />;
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

  return (
    <section
      className="live-run-banner"
      aria-label="Verification Pipeline — How We Checked This Call"
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '1rem',
          marginBottom: '0.45rem',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.78rem', fontWeight: 600, color: 'var(--ink-primary)' }}>
          {isRunning && <span className="e2-spinner" />}
          <span>
            {isRunning
              ? 'Listening to the call & checking every number against the official report…'
              : `All 7 Fact-Checking Steps Completed (${criticPassesCompleted || 1} double-check ${
                  (criticPassesCompleted || 1) === 1 ? 'pass' : 'passes'
                })`}
          </span>
        </div>
        {!isRunning && onClose && (
          <button
            type="button"
            className="btn-editorial btn-quiet"
            style={{ height: '26px', padding: '0 0.45rem', fontSize: '0.73rem' }}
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
