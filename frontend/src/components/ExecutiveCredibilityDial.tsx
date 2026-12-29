import React from 'react';
import { ChevronDown } from 'lucide-react';
import { DATASET_DESCRIPTORS, type AuditReport } from '../types/vericall';

interface ExecutiveCredibilityDialProps {
  report: AuditReport;
}

export const ExecutiveCredibilityDial: React.FC<ExecutiveCredibilityDialProps> = ({
  report,
}) => {
  const [expanded, setExpanded] = React.useState(false);
  const [measuredHeight, setMeasuredHeight] = React.useState<number>(220);
  const proseRef = React.useRef<HTMLParagraphElement | null>(null);

  const score = Math.max(0, Math.min(100, Math.round(report.executive_credibility_index)));
  const [displayScore, setDisplayScore] = React.useState(score);
  const [ringAnimatedScore, setRingAnimatedScore] = React.useState(0);
  const cards = report.discrepancy_cards || [];
  const criticalCount = cards.filter((c) => c.severity === 'CRITICAL').length;
  const descriptor = DATASET_DESCRIPTORS[report.dataset_key] ?? DATASET_DESCRIPTORS.US_10Q;

  React.useEffect(() => {
    setExpanded(false);
  }, [report.audit_id]);

  React.useLayoutEffect(() => {
    const el = proseRef.current;
    if (!el) return;
    setMeasuredHeight(Math.max(72, el.scrollHeight + 4));
  }, [report.executive_summary, expanded]);

  React.useEffect(() => {
    let rafId = 0;
    const startVal = 0;
    const durationMs = 560;
    const t0 = performance.now();
    setRingAnimatedScore(0);
    const frame = window.requestAnimationFrame(() => setRingAnimatedScore(score));

    const tick = (now: number) => {
      const elapsed = Math.min(1, (now - t0) / durationMs);
      const eased = 1 - Math.pow(1 - elapsed, 4);
      setDisplayScore(Math.round(startVal + (score - startVal) * eased));
      if (elapsed < 1) {
        rafId = window.requestAnimationFrame(tick);
      }
    };
    rafId = window.requestAnimationFrame(tick);
    return () => {
      window.cancelAnimationFrame(frame);
      window.cancelAnimationFrame(rafId);
    };
  }, [report.audit_id, score]);

  const claimsPool =
    report.all_audio_claims && report.all_audio_claims.length > 0
      ? report.all_audio_claims
      : cards.map((c) => c.audio_claim);

  const peakHedgingPct =
    claimsPool.length > 0
      ? Math.round(
          Math.max(...claimsPool.map((c) => c.vocal_hedging_score || 0)) * 100,
        )
      : 0;

  const trustLabel =
    score < 55
      ? 'Low Trust · Big Gaps'
      : score < 75
        ? 'Mixed · Check Details'
        : 'High Trust · Matches Report';

  const ringStroke =
    score < 55
      ? 'var(--accent-actual)'
      : score < 75
        ? 'var(--sev-high-text)'
        : 'var(--accent-ok)';
  const trustToneColor =
    score < 55
      ? 'var(--sev-critical-text)'
      : score < 75
        ? 'var(--sev-high-text)'
        : 'var(--verified-text)';

  const radius = 31;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference * (1 - ringAnimatedScore / 100);
  const severityState = score < 55 ? 'is-danger' : score < 75 ? 'is-caution' : 'is-clean';
  const isLongSummary = Boolean(report.executive_summary && report.executive_summary.length > 240);

  return (
    <section
      className="ev2-hero-panel report-hero"
      aria-label="Executive Credibility Scorecard"
    >
      <div style={{ minWidth: 0 }}>
        <div className="ev2-hero-eyebrow hero-eyebrow">
          <span className="ev2-status-chip">FACT-CHECKED REPORT</span>
          <span className="tabular-mono">{report.ticker}</span>
          <span>·</span>
          <span>{report.fiscal_period}</span>
          <span>·</span>
          <span>
            {descriptor.filingTitle} ({descriptor.currencyHint})
          </span>
        </div>

        <h2 className="ev2-hero-title hero-company-name sheet-panel-title">
          {report.company_name}
        </h2>

        <div
          className={`ev2-summary-collapse ${
            isLongSummary && !expanded ? 'is-clamped' : ''
          }`}
          style={{
            maxHeight: isLongSummary ? (expanded ? `${measuredHeight}px` : '64px') : undefined,
          }}
        >
          <p ref={proseRef} className="ev2-hero-verdict">
            {report.executive_summary}
          </p>
        </div>

        {isLongSummary && (
          <button
            type="button"
            className="ev2-summary-toggle-btn"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
          >
            <span>{expanded ? 'Show concise summary' : 'Read full summary'}</span>
            <ChevronDown
              size={13}
              className={`ev2-summary-chevron ${expanded ? 'is-open' : ''}`}
            />
          </button>
        )}
      </div>

      <div className="ev2-meter-block">
        <div className={`ev2-ring-wrap ${severityState}`}>
          <svg
            className="ev2-ring-svg"
            viewBox="0 0 76 76"
            aria-label={`Executive Credibility Index ${score} out of 100`}
            role="img"
          >
            <circle className="ev2-ring-track" cx="38" cy="38" r={radius} />
            <circle
              className="ev2-ring-progress"
              cx="38"
              cy="38"
              r={radius}
              style={{
                stroke: ringStroke,
                strokeDasharray: circumference.toFixed(2),
                strokeDashoffset: dashOffset.toFixed(2),
              }}
            />
          </svg>
          <span className="ev2-ring-num tabular-mono">{displayScore}</span>
        </div>

        <div className="ev2-meter-meta">
          <span className="ev2-meter-label">Trust Score · /100</span>
          <span className="ev2-meter-risk" style={{ color: trustToneColor }}>
            {trustLabel}
          </span>
          <span className="ev2-meter-sub tabular-mono">
            {criticalCount > 0 ? `${criticalCount} critical · ` : ''}
            {peakHedgingPct}% peak hesitation
          </span>
        </div>
      </div>
    </section>
  );
};
