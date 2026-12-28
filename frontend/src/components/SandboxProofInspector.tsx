import React, { useState } from 'react';
import { Check, ChevronDown, ChevronRight, Copy, ShieldCheck, Terminal } from 'lucide-react';
import type { VerifiedMath } from '../types/vericall';

interface SandboxProofInspectorProps {
  verifiedMath: VerifiedMath;
  defaultOpen?: boolean;
}

export const SandboxProofInspector: React.FC<SandboxProofInspectorProps> = ({
  verifiedMath,
  defaultOpen = false,
}) => {
  const [isOpen, setIsOpen] = useState<boolean>(defaultOpen);
  const [copied, setCopied] = useState<boolean>(false);

  const hashHex = verifiedMath.sha256_proof_hash || '';
  const ratioEntries = Object.entries(verifiedMath.forensic_ratios || {});

  const handleCopyProof = async (e: React.MouseEvent) => {
    e.stopPropagation();
    const textPayload = [
      `# VeriCall Zero-Trust Math Verification Proof`,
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
      // Fallback textarea copy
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

  return (
    <div className="proof-drawer">
      <button
        type="button"
        data-testid={`proof-drawer-toggle-${verifiedMath.pair_id}`}
        className="proof-drawer-trigger"
        aria-expanded={isOpen}
        onClick={() => setIsOpen((prev) => !prev)}
      >
        <span
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '0.42rem',
            fontSize: '0.75rem',
            fontWeight: 600,
          }}
        >
          {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          <Terminal size={13} />
          Deterministic Python Decimal Proof (BuiltInCodeExecutor · Service B A2A)
        </span>

        <span
          className="tabular-mono"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '0.32rem',
            fontSize: '0.68rem',
            color: 'var(--text-secondary)',
          }}
        >
          <ShieldCheck size={12} color="#15803d" />
          SHA-256: {hashHex.slice(0, 12)}…{hashHex.slice(-8)}
        </span>
      </button>

      {isOpen && (
        <div className="proof-drawer-content">
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '0.5rem',
              marginBottom: '0.6rem',
            }}
          >
            <div style={{ fontSize: '0.77rem', color: 'var(--text-secondary)' }}>
              {verifiedMath.materiality_summary}
            </div>

            <button
              type="button"
              data-testid={`copy-proof-btn-${verifiedMath.pair_id}`}
              className="btn-editorial tabular-mono"
              onClick={(e) => void handleCopyProof(e)}
            >
              {copied ? <Check size={12} color="#15803d" /> : <Copy size={12} />}
              {copied ? 'Copied Proof & Hash' : 'Copy Proof & Hash'}
            </button>
          </div>

          {ratioEntries.length > 0 && (
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: '0.4rem',
                marginBottom: '0.6rem',
              }}
            >
              {ratioEntries.map(([key, val]) => (
                <span key={key} className="acoustic-chip tabular-mono">
                  {key}: <strong style={{ marginLeft: '4px', color: 'var(--text-primary)' }}>{val}</strong>
                </span>
              ))}
            </div>
          )}

          <div className="form-label" style={{ marginBottom: '0.25rem' }}>
            Executed Python Decimal Source (Isolated Cloud Run Sandbox)
          </div>
          <pre className="code-ledger-block">{verifiedMath.python_code_executed}</pre>

          <div
            className="form-label"
            style={{ marginTop: '0.55rem', marginBottom: '0.25rem' }}
          >
            Sandbox Verified stdout
          </div>
          <pre className="code-ledger-block">{verifiedMath.sandbox_stdout}</pre>

          <div
            className="tabular-mono"
            style={{
              marginTop: '0.55rem',
              padding: '0.4rem 0.6rem',
              backgroundColor: 'var(--bg-canvas)',
              border: '1px solid var(--border-hairline)',
              borderRadius: '3px',
              fontSize: '0.68rem',
              wordBreak: 'break-all',
              color: 'var(--text-secondary)',
            }}
          >
            <strong style={{ color: 'var(--text-primary)' }}>SHA-256 Non-Repudiation Digest:</strong>{' '}
            {hashHex}
          </div>
        </div>
      )}
    </div>
  );
};
