import React, { useState } from 'react';
import { Calculator, Check, Copy, ExternalLink, ShieldCheck } from 'lucide-react';
import type { AuditReport, VerifiedMath } from '../types/vericall';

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
    .replace(/\bbps\b/gi, 'bps')
    .replace(/\bpct\b/gi, '%')
    .replace(/\byoy\b/gi, 'YoY')
    .replace(/\bdio\b/gi, 'Days Inventory (DIO)')
    .replace(/\bdso\b/gi, 'Days Sales (DSO)')
    .replace(/\bfcf\b/gi, 'Free Cash Flow')
    .replace(/\bgaap\b/gi, 'GAAP')
    .replace(/^\w/, (c) => c.toUpperCase());
}

export const SandboxProofInspector: React.FC<SandboxProofInspectorProps> = ({
  verifiedMath,
  report,
  compactInline = false,
  testIdPrefix = 'proof-drawer-toggle-',
  onOpenDeskProof,
}) => {
  const [copied, setCopied] = useState<boolean>(false);
  const [isOpen, setIsOpen] = useState<boolean>(!compactInline);

  const hashHex = verifiedMath.sha256_proof_hash || '';
  const ratioEntries = Object.entries(verifiedMath.forensic_ratios || {});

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
            if (next && onOpenDeskProof) {
              onOpenDeskProof();
            }
          }}
        >
          <Calculator size={11} />
          <span>{isOpen ? 'Hide Math Proof' : 'Verify Math'}</span>
        </button>

        {isOpen && (
          <div className="inline-proof-panel">
            <div style={{ fontSize: '0.72rem', fontWeight: 600, color: 'var(--ink-secondary)' }}>
              Executed Python Decimal Verification:
            </div>
            <pre className="code-block code-ledger-block">{verifiedMath.python_code_executed}</pre>
            <div
              style={{
                fontSize: '0.72rem',
                fontWeight: 600,
                color: 'var(--ink-secondary)',
                marginTop: '0.5rem',
              }}
            >
              Sandbox Verified Output:
            </div>
            <pre className="code-block code-ledger-block">{verifiedMath.sandbox_stdout}</pre>
            <div
              className="tabular-mono"
              style={{
                marginTop: '0.5rem',
                fontSize: '0.69rem',
                color: 'var(--ink-secondary)',
                wordBreak: 'break-all',
              }}
            >
              SHA-256 Non-Repudiation Digest: {hashHex}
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
            gap: '0.5rem',
            marginBottom: '0.65rem',
          }}
        >
          <div style={{ fontSize: '0.88rem', fontWeight: 600, color: 'var(--ink-primary)' }}>
            How This Discrepancy Was Calculated
          </div>
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.3rem',
              fontSize: '0.74rem',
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
            margin: '0 0 0.85rem',
            fontSize: '0.84rem',
            color: 'var(--ink-secondary)',
            lineHeight: 1.55,
          }}
        >
          {verifiedMath.materiality_summary}
        </p>

        {ratioEntries.length > 0 && (
          <table className="clean-kv-table">
            <tbody>
              {ratioEntries.map(([key, val]) => (
                <tr key={key}>
                  <th>{humanRatioName(key)}</th>
                  <td className="tabular-mono">{val}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* 2. Reproducible Python Code & SHA-256 Receipt */}
      <div className="proof-card">
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '0.5rem',
          }}
        >
          <div>
            <div style={{ fontSize: '0.84rem', fontWeight: 600 }}>
              Independent Sandbox Code &amp; Digital Receipt
            </div>
            <div style={{ fontSize: '0.74rem', color: 'var(--ink-muted)' }}>
              Executed in an isolated Python sandbox so numbers are never guessed by AI
            </div>
          </div>

          <div style={{ display: 'flex', gap: '0.4rem' }}>
            <button
              type="button"
              data-testid={`${testIdPrefix}${verifiedMath.pair_id}`}
              aria-expanded={isOpen}
              className="btn-editorial"
              style={{ padding: '0.28rem 0.6rem', fontSize: '0.73rem' }}
              onClick={() => setIsOpen((prev) => !prev)}
            >
              {isOpen ? 'Hide Code' : 'Show Code'}
            </button>
            <button
              type="button"
              data-testid={`copy-proof-btn-${verifiedMath.pair_id}`}
              className="btn-editorial"
              style={{ padding: '0.28rem 0.6rem', fontSize: '0.73rem' }}
              onClick={() => void handleCopyProof()}
            >
              {copied ? <Check size={12} color="#166534" /> : <Copy size={12} />}
              {copied ? 'Copied' : 'Copy Proof'}
            </button>
          </div>
        </div>

        {isOpen && (
          <>
            <pre className="code-block code-ledger-block">{verifiedMath.python_code_executed}</pre>
            <div
              style={{
                fontSize: '0.73rem',
                fontWeight: 600,
                color: 'var(--ink-secondary)',
                marginTop: '0.65rem',
              }}
            >
              Verified Output:
            </div>
            <pre className="code-block code-ledger-block" style={{ marginTop: '0.25rem' }}>
              {verifiedMath.sandbox_stdout}
            </pre>
          </>
        )}

        <div
          className="tabular-mono"
          style={{
            marginTop: '0.75rem',
            paddingTop: '0.65rem',
            borderTop: '1px solid var(--border-hairline)',
            fontSize: '0.7rem',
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

      {/* 3. Complete Report Provenance & Audit Trail Metadata */}
      {report && (
        <div className="proof-card" style={{ fontSize: '0.78rem' }}>
          <div style={{ fontWeight: 600, marginBottom: '0.5rem' }}>Report Audit Trail</div>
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
              {report.created_at_iso && (
                <tr>
                  <th>Generated At</th>
                  <td className="tabular-mono">
                    {new Date(report.created_at_iso).toLocaleString()}
                  </td>
                </tr>
              )}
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
