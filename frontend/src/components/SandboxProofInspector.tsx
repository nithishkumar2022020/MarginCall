import React, { useMemo, useState } from 'react';
import { ArrowDown, Calculator, Check, Code2, Copy, ExternalLink, ShieldCheck } from 'lucide-react';
import {
  formatDecimalDisplay,
  type AuditReport,
  type VerifiedMath,
} from '../types/vericall';

interface SandboxProofInspectorProps {
  verifiedMath: VerifiedMath;
  report?: AuditReport;
  compactInline?: boolean;
  testIdPrefix?: string;
  onOpenDeskProof?: () => void;
}

function humanRatioName(key: string): string {
  return key
    .replace(/_/g, ' ')
    .replace(/\bgm\b/gi, 'Gross Margin')
    .replace(/\bopex\b/gi, 'OpEx')
    .replace(/\bebitda\b/gi, 'EBITDA')
    .replace(/\beps\b/gi, 'EPS')
    .replace(/\barr\b/gi, 'ARR')
    .replace(/\bbps\b/gi, '(bps)')
    .replace(/\bpct\b/gi, '(%)')
    .replace(/\byoy\b/gi, 'YoY')
    .replace(/\bqoq\b/gi, 'QoQ')
    .replace(/\bdio\b/gi, 'Days Inventory (DIO)')
    .replace(/\bdso\b/gi, 'Days Sales (DSO)')
    .replace(/\bfcf\b/gi, 'Free Cash Flow')
    .replace(/\bgaap\b/gi, 'GAAP')
    .replace(/\bsfp\b/gi, 'Supplier Finance (SFP)')
    .replace(/\bdelta\b/gi, 'Change')
    .replace(/\babs\b/gi, 'Absolute')
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .replace(/\(Bps\)/g, '(bps)')
    .replace(/\bVs\b/g, 'vs.');
}

function formatParsedMetricValue(key: string, val: unknown): string {
  if (typeof val === 'boolean') {
    return val ? 'Yes (Flagged)' : 'Within Tolerance';
  }
  if (val === null || val === undefined) {
    return '—';
  }
  const str = String(val).trim();
  const kLower = key.toLowerCase();
  const num = Number.parseFloat(str);
  if (Number.isFinite(num) && /^-?\d+(?:\.\d+)?$/.test(str)) {
    const sign = num > 0 && kLower.includes('delta') ? '+' : '';
    if (kLower.includes('bps')) {
      return `${sign}${Math.round(num)} bps`;
    }
    if (kLower.includes('pct') || kLower.includes('percent')) {
      return `${sign}${num.toFixed(2)}%`;
    }
    return `${sign}${formatDecimalDisplay(str)}`;
  }
  return str;
}

function buildHumanMathRows(verifiedMath: VerifiedMath): Array<{ label: string; value: string }> {
  const seen = new Map<string, string>();

  for (const [k, v] of Object.entries(verifiedMath.forensic_ratios || {})) {
    const label = humanRatioName(k);
    seen.set(label.toLowerCase(), `${label}|||${formatParsedMetricValue(k, v)}`);
  }

  const rawStdout = (verifiedMath.sandbox_stdout || '').trim();
  if (rawStdout.startsWith('{')) {
    try {
      const parsed = JSON.parse(rawStdout) as Record<string, unknown>;
      for (const [k, v] of Object.entries(parsed)) {
        if (v && typeof v === 'object') continue;
        const label = humanRatioName(k);
        if (!seen.has(label.toLowerCase())) {
          seen.set(label.toLowerCase(), `${label}|||${formatParsedMetricValue(k, v)}`);
        }
      }
    } catch {
      // Non-JSON stdout; skip
    }
  }

  return Array.from(seen.values()).map((pair) => {
    const [label, value] = pair.split('|||');
    return { label, value };
  });
}

export const SandboxProofInspector: React.FC<SandboxProofInspectorProps> = ({
  verifiedMath,
  report,
  compactInline = false,
  testIdPrefix = 'proof-drawer-toggle-',
  onOpenDeskProof,
}) => {
  const [copied, setCopied] = useState<boolean>(false);
  const [isOpen, setIsOpen] = useState<boolean>(false);
  const [showRawInCard, setShowRawInCard] = useState<boolean>(false);

  const hashHex = verifiedMath.sha256_proof_hash || '';
  const humanRows = useMemo(() => buildHumanMathRows(verifiedMath), [verifiedMath]);

  const handleCopyProof = async () => {
    const textPayload = [
      `# MarginCall Zero-Trust Math Verification Proof`,
      `# Pair ID: ${verifiedMath.pair_id}`,
      `# SHA-256 Digest: ${hashHex}`,
      ``,
      verifiedMath.python_code_executed.trim(),
      ``,
      `# Sandbox stdout:`,
      `# ${verifiedMath.sandbox_stdout.trim()}`,
    ].join('\n');

    try {
      await navigator.clipboard.writeText(textPayload);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = textPayload;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    }
  };

  if (compactInline) {
    return (
      <div className="inline-proof-drawer">
        <button
          type="button"
          data-testid={`${testIdPrefix}${verifiedMath.pair_id}`}
          aria-expanded={isOpen}
          className="inline-meta-link"
          onClick={() => {
            const next = !isOpen;
            setIsOpen(next);
            if (!next) {
              setShowRawInCard(false);
            }
          }}
        >
          <Calculator size={11} />
          <span>{isOpen ? 'Hide Math Check' : 'Verify Math'}</span>
        </button>

        {isOpen && (
          <div className="inline-proof-panel">
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '8px',
                marginBottom: '6px',
              }}
            >
              <span
                style={{
                  fontSize: '11.5px',
                  fontWeight: 600,
                  color: 'var(--verified-text)',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '4px',
                }}
              >
                <ShieldCheck size={12} />
                Verified Decimal Calculation
              </span>

              {onOpenDeskProof && (
                <button
                  type="button"
                  className="inline-meta-link"
                  onClick={() => onOpenDeskProof()}
                >
                  <span>Full Breakdown</span>
                  <ArrowDown size={10} />
                </button>
              )}
            </div>

            <p
              style={{
                margin: '0 0 8px',
                fontSize: '12px',
                lineHeight: 1.5,
                color: 'var(--ink-secondary)',
              }}
            >
              {verifiedMath.materiality_summary}
            </p>

            {humanRows.length > 0 && (
              <table className="clean-kv-table" style={{ marginBottom: '8px' }}>
                <tbody>
                  {humanRows.slice(0, 4).map((row) => (
                    <tr key={row.label}>
                      <th>{row.label}</th>
                      <td className="tabular-mono">{row.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '6px',
              }}
            >
              <span
                className="tabular-mono"
                style={{ fontSize: '10.5px', color: 'var(--ink-muted)', wordBreak: 'break-all' }}
              >
                SHA-256 Non-Repudiation Digest: {hashHex}
              </span>

              <button
                type="button"
                className="inline-meta-link"
                onClick={() => setShowRawInCard((prev) => !prev)}
              >
                <Code2 size={10} />
                <span>{showRawInCard ? 'Hide Python Code' : 'Technical Code'}</span>
              </button>
            </div>

            {/* Preserves exact unmodified Python & stdout strings for SHA-256 audit verification */}
            <div className={showRawInCard ? 'ev2-raw-receipt-open' : 'ev2-raw-receipt-collapsed'}>
              <pre className="code-block code-ledger-block">
                {verifiedMath.python_code_executed}
              </pre>
              <pre className="code-block code-ledger-block">
                {verifiedMath.sandbox_stdout}
              </pre>
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="desk-padded-scroll" aria-label="Calculation and Audit Proof">
      {/* 1. Plain-English Calculation Breakdown */}
      <div className="proof-card">
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '8px',
            marginBottom: '8px',
          }}
        >
          <div style={{ fontSize: '13.5px', fontWeight: 600, color: 'var(--ink-primary)' }}>
            How This Discrepancy Was Calculated
          </div>
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              fontSize: '11.5px',
              color: 'var(--verified-text)',
              fontWeight: 600,
            }}
          >
            <ShieldCheck size={14} />
            Exact Decimal Math Verified
          </span>
        </div>

        <p
          style={{
            margin: '0 0 12px',
            fontSize: '13px',
            color: 'var(--ink-secondary)',
            lineHeight: 1.55,
          }}
        >
          {verifiedMath.materiality_summary}
        </p>

        {humanRows.length > 0 && (
          <table className="clean-kv-table">
            <tbody>
              {humanRows.map((row) => (
                <tr key={row.label}>
                  <th>{row.label}</th>
                  <td className="tabular-mono">{row.value}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* 2. Reproducible Python Code & SHA-256 Receipt (Collapsed by default so raw JSON never clutters!) */}
      <div className="proof-card">
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '8px',
          }}
        >
          <div>
            <div style={{ fontSize: '13px', fontWeight: 600 }}>
              Independent Sandbox Code &amp; Digital Receipt
            </div>
            <div style={{ fontSize: '11.5px', color: 'var(--ink-muted)' }}>
              Executed in an isolated Python sandbox so numbers are never guessed by AI
            </div>
          </div>

          <div style={{ display: 'flex', gap: '6px' }}>
            <button
              type="button"
              data-testid={`${testIdPrefix}${verifiedMath.pair_id}`}
              aria-expanded={isOpen}
              className="btn-editorial"
              style={{ height: '28px', padding: '0 10px', fontSize: '11.5px' }}
              onClick={() => setIsOpen((prev) => !prev)}
            >
              {isOpen ? 'Hide Code' : 'Show Code'}
            </button>
            <button
              type="button"
              data-testid={`copy-proof-btn-${verifiedMath.pair_id}`}
              className="btn-editorial"
              style={{ height: '28px', padding: '0 10px', fontSize: '11.5px' }}
              onClick={() => void handleCopyProof()}
            >
              {copied ? <Check size={12} color="#166534" /> : <Copy size={12} />}
              {copied ? 'Copied' : 'Copy Proof'}
            </button>
          </div>
        </div>

        {isOpen && (
          <div style={{ animation: 'e2PanelGlide 200ms var(--ease-out-expo)' }}>
            <pre className="code-block code-ledger-block">{verifiedMath.python_code_executed}</pre>
            <div
              style={{
                fontSize: '11.5px',
                fontWeight: 600,
                color: 'var(--ink-secondary)',
                marginTop: '10px',
              }}
            >
              Sandbox Cryptographic Payload:
            </div>
            <pre className="code-block code-ledger-block" style={{ marginTop: '4px' }}>
              {verifiedMath.sandbox_stdout}
            </pre>
          </div>
        )}

        <div
          className="tabular-mono"
          style={{
            marginTop: '10px',
            paddingTop: '9px',
            borderTop: '1px solid var(--border-1)',
            fontSize: '11px',
            color: 'var(--ink-muted)',
            wordBreak: 'break-all',
          }}
        >
          <strong style={{ color: 'var(--ink-secondary)' }}>
            SHA-256 Non-Repudiation Digest:
          </strong>{' '}
          {hashHex}
        </div>
      </div>

      {/* 3. Report Provenance Metadata */}
      {report && (
        <div className="proof-card" style={{ fontSize: '12px' }}>
          <div style={{ fontWeight: 600, marginBottom: '6px' }}>Report Audit Trail</div>
          <table className="clean-kv-table">
            <tbody>
              <tr>
                <th>Report ID</th>
                <td className="tabular-mono">{report.audit_id}</td>
              </tr>
              <tr>
                <th>Document Security Scan</th>
                <td className="tabular-mono">{report.model_armor_status}</td>
              </tr>
              <tr>
                <th>Compliance Verification Passes</th>
                <td className="tabular-mono">{report.critic_passes_completed || 1}</td>
              </tr>
              {report.cloud_trace_url && (
                <tr>
                  <th>Distributed Cloud Trace</th>
                  <td>
                    <a
                      href={report.cloud_trace_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      style={{
                        color: 'var(--ink-primary)',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '4px',
                      }}
                    >
                      Open Trace <ExternalLink size={11} />
                    </a>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
