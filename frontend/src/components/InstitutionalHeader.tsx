import React, { useState } from 'react';
import {
  Activity,
  ExternalLink,
  FileUp,
  Lock,
  LogIn,
  LogOut,
  Mic,
  Play,
  ShieldCheck,
  Terminal,
  X,
} from 'lucide-react';
import type { RunAuditParams, LedgerSourceMode } from '../hooks/useAuditPipeline';
import type { TerminalSessionState } from '../lib/firebase';
import {
  DATASET_DESCRIPTORS,
  type AuditReport,
  type DatasetKey,
  type DensityMode,
} from '../types/vericall';

interface InstitutionalHeaderProps {
  report: AuditReport;
  selectedDataset: DatasetKey;
  onSelectDataset: (dataset: DatasetKey) => void;
  density: DensityMode;
  onChangeDensity: (density: DensityMode) => void;
  sourceMode: LedgerSourceMode;
  isRunningAudit: boolean;
  onRunAudit: (params: RunAuditParams) => Promise<boolean>;
  onOpenCopilot: () => void;
  authSession: TerminalSessionState;
  onSignInGuest: () => Promise<void>;
  onSignInGoogle: () => Promise<void>;
  onSignOut: () => Promise<void>;
  authError: string | null;
}

const DATASET_ORDER: DatasetKey[] = ['US_10Q', 'SEBI_LODR', 'IPO_DRHP'];

export const InstitutionalHeader: React.FC<InstitutionalHeaderProps> = ({
  report,
  selectedDataset,
  onSelectDataset,
  density,
  onChangeDensity,
  sourceMode,
  isRunningAudit,
  onRunAudit,
  onOpenCopilot,
  authSession,
  onSignInGuest,
  onSignInGoogle,
  onSignOut,
  authError,
}) => {
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalDataset, setModalDataset] = useState<DatasetKey>(selectedDataset);
  const [auditMode, setAuditMode] = useState<'fast' | 'thorough'>('thorough');
  const [companyName, setCompanyName] = useState('');
  const [ticker, setTicker] = useState('');
  const [fiscalPeriod, setFiscalPeriod] = useState('');
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [isAuthBusy, setIsAuthBusy] = useState(false);

  const openRunModal = () => {
    setModalDataset(selectedDataset);
    setIsModalOpen(true);
  };

  const handleModalSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const started = await onRunAudit({
      datasetKey: modalDataset,
      mode: auditMode,
      companyName,
      ticker,
      fiscalPeriod,
      pdfFile,
      audioFile,
    });
    if (started) {
      setIsModalOpen(false);
    }
  };

  const handleGuestClick = async () => {
    setIsAuthBusy(true);
    try {
      await onSignInGuest();
    } finally {
      setIsAuthBusy(false);
    }
  };

  const handleGoogleClick = async () => {
    setIsAuthBusy(true);
    try {
      await onSignInGoogle();
    } finally {
      setIsAuthBusy(false);
    }
  };

  const armorStatus = report.model_armor_status || 'CLEAN';
  const traceHref =
    report.cloud_trace_url ||
    'https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328';

  return (
    <>
      <header className="institutional-header">
        <div className="header-top-rule" />
        <div className="header-inner">
          {/* Masthead */}
          <div className="masthead-brand">
            <span className="masthead-kicker">
              EDITION V2 · ZERO-TRUST ADK 2.X MULTIMODAL COMPLIANCE LEDGER ·{' '}
              {sourceMode === 'LIVE_FIRESTORE'
                ? 'FIRESTORE LIVE SYNC'
                : sourceMode === 'LIVE_REST'
                  ? 'ORCHESTRATOR LIVE'
                  : 'SHOWCASE SNAPSHOT'}
            </span>
            <h1 className="masthead-title">
              VeriCall{' '}
              <span className="masthead-subtitle">
                · Institutional Forensic Filing &amp; Earnings Audit
              </span>
            </h1>
          </div>

          {/* Controls Strip */}
          <div className="header-controls-row">
            {/* Dataset Switcher Pills */}
            <nav className="segmented-group" aria-label="Statutory Dataset Switcher">
              {DATASET_ORDER.map((dsKey) => {
                const desc = DATASET_DESCRIPTORS[dsKey];
                const active = selectedDataset === dsKey;
                return (
                  <button
                    key={dsKey}
                    type="button"
                    data-testid={`dataset-pill-${dsKey}`}
                    className={`segmented-pill ${active ? 'is-active' : ''}`}
                    onClick={() => onSelectDataset(dsKey)}
                    title={`${desc.regulatoryRegime} (${desc.currencyHint})`}
                  >
                    {desc.pillLabel}
                  </button>
                );
              })}
            </nav>

            {/* Density Toggle */}
            <div className="segmented-group" role="group" aria-label="Sheet Density Mode">
              <button
                type="button"
                data-testid="density-comfortable"
                className={`segmented-pill ${density === 'comfortable' ? 'is-active' : ''}`}
                onClick={() => onChangeDensity('comfortable')}
              >
                Comfortable
              </button>
              <button
                type="button"
                data-testid="density-compact"
                className={`segmented-pill ${density === 'compact' ? 'is-active' : ''}`}
                onClick={() => onChangeDensity('compact')}
              >
                Compact
              </button>
            </div>

            {/* Security & Zero-Trust A2A Status Badges */}
            <span
              className="status-badge tabular-mono"
              title="Google Cloud Model Armor indirect prompt injection & Cloud SDP PII/MNPI screen"
            >
              <span
                className={`status-dot ${
                  armorStatus === 'CLEAN'
                    ? ''
                    : armorStatus === 'SANITIZED'
                      ? 'is-warn'
                      : 'is-critical'
                }`}
              />
              <ShieldCheck size={13} />
              Model Armor: {armorStatus}
            </span>

            <span
              className="status-badge tabular-mono"
              title="Service B vericall-math-verifier isolated behind OIDC IAM & BuiltInCodeExecutor"
            >
              <Lock size={12} />
              Zero-Trust A2A
            </span>

            {/* Cloud Trace Deep Link */}
            <a
              href={traceHref}
              target="_blank"
              rel="noopener noreferrer"
              className="btn-editorial tabular-mono"
              title={
                report.cloud_trace_id
                  ? `Open Cloud Trace ${report.cloud_trace_id}`
                  : 'Open Google Cloud Trace'
              }
            >
              <Activity size={13} />
              Trace
              <ExternalLink size={11} />
            </a>

            {/* Run Live Audit / Upload Filing */}
            <button
              type="button"
              data-testid="open-run-audit-modal"
              className="btn-editorial"
              onClick={openRunModal}
              disabled={isRunningAudit}
            >
              <FileUp size={13} />
              {isRunningAudit ? 'Auditing Filing…' : 'Run Live Audit'}
            </button>

            {/* Ask Live Copilot */}
            <button
              type="button"
              data-testid="open-live-copilot"
              className="btn-editorial btn-editorial-primary"
              onClick={onOpenCopilot}
            >
              <Mic size={13} />
              Ask Live Copilot
            </button>

            {/* Auth Session Pill */}
            {authSession.uid ? (
              <div className="segmented-group" style={{ padding: '2px 4px', gap: '4px' }}>
                <span
                  className="tabular-mono"
                  style={{
                    fontSize: '0.7rem',
                    padding: '0.2rem 0.45rem',
                    color: 'var(--text-primary)',
                  }}
                  title={`Authenticated UID: ${authSession.uid}`}
                >
                  <Terminal
                    size={11}
                    style={{ display: 'inline', verticalAlign: '-1px', marginRight: '4px' }}
                  />
                  {authSession.isAnonymous
                    ? `Terminal · ${authSession.uid.slice(0, 6)}`
                    : authSession.displayName || authSession.email || 'Analyst'}
                </span>
                {authSession.isAnonymous && authSession.firebaseReady && (
                  <button
                    type="button"
                    className="segmented-pill"
                    onClick={handleGoogleClick}
                    disabled={isAuthBusy}
                    title="Upgrade anonymous terminal session with Google Sign-In"
                  >
                    Google
                  </button>
                )}
                <button
                  type="button"
                  className="segmented-pill"
                  onClick={() => void onSignOut()}
                  title="End terminal session"
                >
                  <LogOut size={12} />
                </button>
              </div>
            ) : (
              <div className="segmented-group">
                <button
                  type="button"
                  data-testid="guest-terminal-entry"
                  className="segmented-pill is-active"
                  onClick={handleGuestClick}
                  disabled={isAuthBusy}
                  title="One-Click Institutional Terminal Entry (Firebase Anonymous Auth)"
                >
                  <Terminal
                    size={11}
                    style={{ display: 'inline', verticalAlign: '-1px', marginRight: '4px' }}
                  />
                  Terminal Entry
                </button>
                <button
                  type="button"
                  data-testid="google-signin-button"
                  className="segmented-pill"
                  onClick={handleGoogleClick}
                  disabled={isAuthBusy}
                  title="Sign in with Institutional Google Account"
                >
                  <LogIn
                    size={11}
                    style={{ display: 'inline', verticalAlign: '-1px', marginRight: '4px' }}
                  />
                  Google Sign-In
                </button>
              </div>
            )}
          </div>
        </div>

        {authError && (
          <div
            style={{
              backgroundColor: 'var(--sev-high-bg)',
              borderTop: '1px solid var(--sev-high-border)',
              color: 'var(--sev-high-text)',
              fontSize: '0.74rem',
              padding: '0.35rem var(--sheet-px)',
              textAlign: 'center',
            }}
          >
            {authError}
          </div>
        )}
      </header>

      {/* Run Live Audit / Upload Statutory Filing Modal */}
      {isModalOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="run-audit-modal-title"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setIsModalOpen(false);
            }
          }}
        >
          <div className="modal-sheet">
            <div className="sheet-panel-header">
              <div>
                <div className="sheet-panel-kicker">ADK 2.x Multimodal Execution</div>
                <h2 id="run-audit-modal-title" className="sheet-panel-title">
                  Run Live Forensic Audit / Upload Statutory Filing
                </h2>
              </div>
              <button
                type="button"
                className="btn-editorial"
                onClick={() => setIsModalOpen(false)}
                aria-label="Close modal"
              >
                <X size={14} />
              </button>
            </div>

            <form onSubmit={(e) => void handleModalSubmit(e)} className="sheet-panel-body">
              <div className="form-field">
                <label className="form-label">Regulatory Jurisdiction &amp; Benchmark Bundle</label>
                <div className="segmented-group" style={{ width: 'fit-content' }}>
                  {DATASET_ORDER.map((dsKey) => (
                    <button
                      key={dsKey}
                      type="button"
                      className={`segmented-pill ${modalDataset === dsKey ? 'is-active' : ''}`}
                      onClick={() => setModalDataset(dsKey)}
                    >
                      {DATASET_DESCRIPTORS[dsKey].pillLabel} ·{' '}
                      {DATASET_DESCRIPTORS[dsKey].currencyHint}
                    </button>
                  ))}
                </div>
              </div>

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: '1fr 1fr',
                  gap: '0.75rem',
                }}
              >
                <div className="form-field">
                  <label className="form-label" htmlFor="audit-company-input">
                    Issuer Name (Optional for Showcase)
                  </label>
                  <input
                    id="audit-company-input"
                    type="text"
                    className="form-input"
                    placeholder="e.g. Apex Cloud Semiconductor"
                    value={companyName}
                    onChange={(e) => setCompanyName(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label className="form-label" htmlFor="audit-ticker-input">
                    Ticker / Scrip Code
                  </label>
                  <input
                    id="audit-ticker-input"
                    type="text"
                    className="form-input tabular-mono"
                    placeholder="e.g. APXC / VANGINF.NS"
                    value={ticker}
                    onChange={(e) => setTicker(e.target.value)}
                  />
                </div>
              </div>

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: '1fr 1fr',
                  gap: '0.75rem',
                }}
              >
                <div className="form-field">
                  <label className="form-label" htmlFor="audit-period-input">
                    Fiscal Period
                  </label>
                  <input
                    id="audit-period-input"
                    type="text"
                    className="form-input"
                    placeholder="e.g. Q3 FY2026"
                    value={fiscalPeriod}
                    onChange={(e) => setFiscalPeriod(e.target.value)}
                  />
                </div>

                <div className="form-field">
                  <label className="form-label">Compliance Critic Depth</label>
                  <div className="segmented-group" style={{ width: 'fit-content' }}>
                    <button
                      type="button"
                      className={`segmented-pill ${auditMode === 'thorough' ? 'is-active' : ''}`}
                      onClick={() => setAuditMode('thorough')}
                    >
                      Thorough (Up to 3 Passes)
                    </button>
                    <button
                      type="button"
                      className={`segmented-pill ${auditMode === 'fast' ? 'is-active' : ''}`}
                      onClick={() => setAuditMode('fast')}
                    >
                      Fast (2 Passes)
                    </button>
                  </div>
                </div>
              </div>

              <div
                style={{
                  padding: '0.75rem',
                  backgroundColor: 'var(--bg-canvas)',
                  border: '1px solid var(--border-hairline)',
                  borderRadius: '3px',
                  marginBottom: '0.9rem',
                }}
              >
                <div className="form-label" style={{ marginBottom: '0.45rem' }}>
                  Custom Evidence Upload (Leave blank to execute live ADK run on canonical{' '}
                  {DATASET_DESCRIPTORS[modalDataset].pillLabel} vault bundle)
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.65rem' }}>
                  <div>
                    <label
                      htmlFor="upload-pdf-input"
                      style={{ fontSize: '0.74rem', color: 'var(--text-secondary)', display: 'block' }}
                    >
                      Statutory Filing PDF (10-Q / Reg 33 / DRHP)
                    </label>
                    <input
                      id="upload-pdf-input"
                      type="file"
                      accept=".pdf,application/pdf"
                      style={{ fontSize: '0.74rem', marginTop: '0.25rem', width: '100%' }}
                      onChange={(e) => setPdfFile(e.target.files?.[0] ?? null)}
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="upload-audio-input"
                      style={{ fontSize: '0.74rem', color: 'var(--text-secondary)', display: 'block' }}
                    >
                      Earnings Call / Roadshow Audio (WAV / MP3)
                    </label>
                    <input
                      id="upload-audio-input"
                      type="file"
                      accept="audio/*,.wav,.mp3,.m4a"
                      style={{ fontSize: '0.74rem', marginTop: '0.25rem', width: '100%' }}
                      onChange={(e) => setAudioFile(e.target.files?.[0] ?? null)}
                    />
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.55rem' }}>
                <button
                  type="button"
                  className="btn-editorial"
                  onClick={() => setIsModalOpen(false)}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn-editorial btn-editorial-primary"
                  disabled={isRunningAudit}
                >
                  <Play size={13} />
                  {isRunningAudit ? 'Dispatching ADK Workflow…' : 'Execute Live Forensic Audit'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
};
