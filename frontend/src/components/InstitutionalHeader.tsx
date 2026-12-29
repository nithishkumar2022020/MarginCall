import React, { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  ExternalLink,
  FileUp,
  LogIn,
  LogOut,
  Moon,
  Play,
  SlidersHorizontal,
  Sparkles,
  Sun,
  X,
} from 'lucide-react';
import type { HaloTheme } from '../App';
import type { LedgerSourceMode, RunAuditParams } from '../hooks/useAuditPipeline';
import type { TerminalSessionState } from '../lib/firebase';
import {
  DATASET_DESCRIPTORS,
  type AuditReport,
  type DatasetKey,
  type DensityMode,
} from '../types/vericall';
import type { FriendlyStateKind } from './FriendlyAnimojiState';

interface InstitutionalHeaderProps {
  report: AuditReport;
  selectedDataset: DatasetKey;
  onSelectDataset: (dataset: DatasetKey) => void;
  density: DensityMode;
  onChangeDensity: (density: DensityMode) => void;
  haloTheme: HaloTheme;
  onChangeHaloTheme: (theme: HaloTheme) => void;
  sourceMode: LedgerSourceMode;
  isRunningAudit: boolean;
  isScrolled?: boolean;
  onRunAudit: (params: RunAuditParams) => Promise<boolean>;
  onOpenCopilot: () => void;
  onTogglePipelineDrawer: () => void;
  isPipelineDrawerOpen: boolean;
  authSession: TerminalSessionState;
  onSignInGuest: () => Promise<void>;
  onSignInGoogle: () => Promise<void>;
  onSignOut: () => Promise<void>;
  previewState?: FriendlyStateKind | null;
  onSelectPreviewState?: (state: FriendlyStateKind | null) => void;
}

const REPORT_NAV_ITEMS: Array<{
  key: DatasetKey;
  label: string;
  subLabel: string;
}> = [
  { key: 'US_10Q', label: 'US Form 10-Q', subLabel: 'SEC' },
  { key: 'SEBI_LODR', label: 'India Quarterly', subLabel: 'SEBI' },
  { key: 'IPO_DRHP', label: 'IPO Prospectus', subLabel: 'DRHP' },
];

const HALO_THEME_OPTIONS: Array<{ key: HaloTheme; label: string }> = [
  { key: 'G1xG2', label: 'G1×G2 Studio' },
  { key: 'G1', label: 'G1 Porcelain' },
  { key: 'G2', label: 'G2 Orbital' },
  { key: 'G3', label: 'G3 Nebula Dark' },
];

const PREVIEW_SCREEN_OPTIONS: Array<{ kind: FriendlyStateKind | null; label: string }> = [
  { kind: null, label: 'Normal View' },
  { kind: 'NOT_FOUND', label: 'Lost Page (404)' },
  { kind: 'CORRUPT_FILE', label: 'Broken File' },
  { kind: 'AUTH_FORBIDDEN', label: 'VIP Locked' },
  { kind: 'PROMPT_BLOCKED', label: 'Referee Whistle' },
  { kind: 'NETWORK_HICCUP', label: 'Wi-Fi Hiccup' },
  { kind: 'VOICE_SHY', label: 'Mic Shy' },
  { kind: 'CLEAN_REPORT', label: '100% Honest Call' },
];

export const InstitutionalHeader: React.FC<InstitutionalHeaderProps> = ({
  report,
  selectedDataset,
  onSelectDataset,
  density,
  onChangeDensity,
  haloTheme,
  onChangeHaloTheme,
  sourceMode,
  isRunningAudit,
  isScrolled = false,
  onRunAudit,
  onOpenCopilot,
  onTogglePipelineDrawer,
  isPipelineDrawerOpen,
  authSession,
  onSignInGuest,
  onSignInGoogle,
  onSignOut,
  previewState = null,
  onSelectPreviewState,
}) => {
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const [modalDataset, setModalDataset] = useState<DatasetKey>(selectedDataset);
  const [auditMode, setAuditMode] = useState<'fast' | 'thorough'>('thorough');
  const [companyName, setCompanyName] = useState('');
  const [ticker, setTicker] = useState('');
  const [fiscalPeriod, setFiscalPeriod] = useState('');
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [isAuthBusy, setIsAuthBusy] = useState(false);

  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setIsMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  useEffect(() => {
    if (!isModalOpen && !isMenuOpen) {
      return undefined;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        setIsModalOpen(false);
        setIsMenuOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isModalOpen, isMenuOpen]);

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

  const traceHref =
    report.cloud_trace_url ||
    'https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328';

  return (
    <>
      <header className={`masthead-bar ${isScrolled ? 'is-scrolled' : ''}`}>
        <div className="masthead-inner">
          {/* Left: Option E2 Architectural Square Brand Mark + Flush Underline Company Tabs */}
          <div className="masthead-left">
            <div className="brand-lockup">
              <span className="e2-brand-mark" aria-hidden="true">
                <svg width="13" height="13" viewBox="0 0 16 16" fill="none">
                  <rect x="2" y="3" width="2.5" height="10" fill="currentColor" />
                  <rect x="6.75" y="1.5" width="2.5" height="13" fill="currentColor" />
                  <rect x="11.5" y="5" width="2.5" height="8" fill="currentColor" />
                </svg>
              </span>
              <h1 className="brand-wordmark">MarginCall</h1>
              <span className="brand-divider" aria-hidden="true" />
              <span className="brand-tagline">Earnings Call Fact-Checker</span>
            </div>

            <nav className="report-nav-tabs" aria-label="Company Audit Reports">
              {REPORT_NAV_ITEMS.map((item) => {
                const active = selectedDataset === item.key && !previewState;
                return (
                  <button
                    key={item.key}
                    type="button"
                    data-testid={`dataset-pill-${item.key}`}
                    className={`report-tab ${active ? 'is-active' : ''}`}
                    onClick={() => onSelectDataset(item.key)}
                  >
                    <span>{item.label}</span>
                    <span className="report-tab-sub">{item.subLabel}</span>
                  </button>
                );
              })}
            </nav>
          </div>

          {/* Right: Crisp Rectangular Architectural Controls */}
          <div className="masthead-actions">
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

            <button
              type="button"
              data-testid="toggle-halo-theme"
              className="btn-editorial btn-halo-toggle"
              aria-pressed={haloTheme === 'G3'}
              aria-label={
                haloTheme === 'G3'
                  ? 'Switch to Daylight studio theme'
                  : 'Switch to G3 Dark Nebula theme'
              }
              title={
                haloTheme === 'G3'
                  ? 'Switch back to G1×G2 Daylight Studio'
                  : 'Switch to G3 Antigravity Dark Nebula'
              }
              onClick={() => onChangeHaloTheme(haloTheme === 'G3' ? 'G1xG2' : 'G3')}
            >
              {haloTheme === 'G3' ? <Sun size={14} /> : <Moon size={14} />}
              <span>{haloTheme === 'G3' ? 'Light' : 'Dark'}</span>
            </button>

            <button
              type="button"
              data-testid="open-run-audit-modal"
              className="btn-editorial"
              onClick={openRunModal}
              disabled={isRunningAudit}
            >
              {isRunningAudit ? <span className="e2-spinner" /> : <FileUp size={14} />}
              <span>{isRunningAudit ? 'Checking Call…' : 'Check New Call'}</span>
            </button>

            <button
              type="button"
              data-testid="open-live-copilot"
              className="btn-editorial btn-editorial-primary btn-copilot-halo"
              onClick={onOpenCopilot}
            >
              <span className="e2-live-dot" aria-hidden="true" />
              <span>Ask Voice Assistant</span>
            </button>

            {/* Tucked Display, Account & Friendly Screen Preview Popover */}
            <div className="details-popover-wrap" ref={menuRef}>
              <button
                type="button"
                data-testid="audit-details-menu-btn"
                className="btn-editorial btn-quiet"
                onClick={() => setIsMenuOpen((prev) => !prev)}
                title="Display settings, account, and screen previews"
              >
                <SlidersHorizontal size={14} />
                <span>More</span>
              </button>

              {isMenuOpen && (
                <div className="details-popover" role="dialog" aria-label="Settings and Previews">
                  <div style={{ fontWeight: 600, marginBottom: '0.5rem', color: 'var(--ink-primary)' }}>
                    Report Status &amp; Options
                  </div>

                  <div
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '0.4rem',
                      paddingBottom: '0.75rem',
                      borderBottom: '1px solid var(--border-e2)',
                      color: 'var(--ink-secondary)',
                      fontSize: '0.76rem',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span>Connection</span>
                      <strong style={{ color: 'var(--ink-primary)' }}>
                        {sourceMode === 'LIVE_FIRESTORE'
                          ? 'Live Cloud Sync'
                          : sourceMode === 'LIVE_REST'
                            ? 'Live Server'
                            : 'Ready Snapshot'}
                      </strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span>Document Security Scan</span>
                      <strong className="tabular-mono" style={{ color: 'var(--ink-primary)' }}>
                        {report.model_armor_status || 'CLEAN'}
                      </strong>
                    </div>
                    <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.35rem' }}>
                      <button
                        type="button"
                        className="btn-editorial"
                        style={{ flex: 1, justifyContent: 'center', fontSize: '0.73rem', height: '30px' }}
                        onClick={() => {
                          onTogglePipelineDrawer();
                          setIsMenuOpen(false);
                        }}
                      >
                        <CheckCircle2 size={12} />
                        {isPipelineDrawerOpen ? 'Hide 7-Step Trail' : 'Show 7-Step Trail'}
                      </button>
                      <a
                        href={traceHref}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="btn-editorial"
                        style={{ fontSize: '0.73rem', height: '30px' }}
                      >
                        Cloud Trace
                        <ExternalLink size={11} />
                      </a>
                    </div>
                  </div>

                  {/* Antigravity × Gemini Halo Atmosphere Presets (G1–G3) */}
                  <div
                    style={{
                      padding: '0.7rem 0',
                      borderBottom: '1px solid var(--border-e2)',
                    }}
                  >
                    <div
                      style={{
                        fontSize: '0.72rem',
                        color: 'var(--ink-muted)',
                        marginBottom: '0.42rem',
                        fontWeight: 600,
                        display: 'flex',
                        alignItems: 'center',
                        gap: '0.3rem',
                      }}
                    >
                      <Sparkles size={11} />
                      <span>Halo Atmosphere (G1–G3)</span>
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.32rem' }}>
                      {HALO_THEME_OPTIONS.map((opt) => {
                        const active = haloTheme === opt.key;
                        return (
                          <button
                            key={opt.key}
                            type="button"
                            data-testid={`halo-preset-${opt.key}`}
                            className={`feedback-tag-btn ${active ? 'is-voted' : ''}`}
                            onClick={() => onChangeHaloTheme(opt.key)}
                          >
                            {opt.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Friendly Memoji Error & Edge-Case Screen Previewer */}
                  {onSelectPreviewState && (
                    <div
                      style={{
                        padding: '0.7rem 0',
                        borderBottom: '1px solid var(--border-e2)',
                      }}
                    >
                      <div style={{ fontSize: '0.72rem', color: 'var(--ink-muted)', marginBottom: '0.42rem', fontWeight: 600 }}>
                        Preview Friendly Error &amp; Edge Screens
                      </div>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.32rem' }}>
                        {PREVIEW_SCREEN_OPTIONS.map((opt) => {
                          const active = previewState === opt.kind;
                          return (
                            <button
                              key={opt.label}
                              type="button"
                              data-testid={`preview-state-${opt.kind ?? 'NORMAL'}`}
                              className={`feedback-tag-btn ${active ? 'is-voted' : ''}`}
                              onClick={() => {
                                onSelectPreviewState(opt.kind);
                                setIsMenuOpen(false);
                              }}
                            >
                              {opt.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Account / Session */}
                  <div style={{ paddingTop: '0.7rem' }}>
                    <div style={{ fontSize: '0.72rem', color: 'var(--ink-muted)', marginBottom: '0.4rem' }}>
                      Account
                    </div>
                    {authSession.uid ? (
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.5rem' }}>
                        <span className="tabular-mono" style={{ fontSize: '0.74rem' }}>
                          {authSession.isAnonymous
                            ? `Guest (${authSession.uid.slice(0, 6)})`
                            : authSession.displayName || authSession.email || 'Signed In'}
                        </span>
                        <div style={{ display: 'flex', gap: '0.35rem' }}>
                          {authSession.isAnonymous && authSession.firebaseReady && (
                            <button
                              type="button"
                              className="btn-editorial"
                              style={{ fontSize: '0.72rem', height: '28px', padding: '0 0.55rem' }}
                              onClick={() => void handleGoogleClick()}
                              disabled={isAuthBusy}
                            >
                              Google
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn-editorial"
                            style={{ fontSize: '0.72rem', height: '28px', padding: '0 0.55rem' }}
                            onClick={() => void onSignOut()}
                          >
                            <LogOut size={12} />
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div style={{ display: 'flex', gap: '0.4rem' }}>
                        <button
                          type="button"
                          data-testid="guest-terminal-entry"
                          className="btn-editorial btn-editorial-primary"
                          style={{ flex: 1, justifyContent: 'center', fontSize: '0.73rem', height: '30px' }}
                          onClick={() => void handleGuestClick()}
                          disabled={isAuthBusy}
                        >
                          Continue as Guest
                        </button>
                        <button
                          type="button"
                          data-testid="google-signin-button"
                          className="btn-editorial"
                          style={{ flex: 1, justifyContent: 'center', fontSize: '0.73rem', height: '30px' }}
                          onClick={() => void handleGoogleClick()}
                          disabled={isAuthBusy}
                        >
                          <LogIn size={12} />
                          Google
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* Clean Upload / Check New Call Modal */}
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
                <div className="sheet-panel-kicker">Check a Call Against Its Official Report</div>
                <h2 id="run-audit-modal-title" className="sheet-panel-title">
                  Compare an Earnings Call Recording to the Company Filing
                </h2>
              </div>
              <button
                type="button"
                className="btn-editorial btn-quiet"
                onClick={() => setIsModalOpen(false)}
                aria-label="Close modal"
              >
                <X size={15} />
              </button>
            </div>

            <form onSubmit={(e) => void handleModalSubmit(e)} className="sheet-panel-body">
              <div className="form-field">
                <label className="form-label">Report Type</label>
                <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
                  {REPORT_NAV_ITEMS.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      className={`btn-editorial ${modalDataset === item.key ? 'btn-editorial-primary' : ''}`}
                      onClick={() => setModalDataset(item.key)}
                    >
                      {item.label} ({DATASET_DESCRIPTORS[item.key].currencyHint})
                    </button>
                  ))}
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                <div className="form-field">
                  <label className="form-label" htmlFor="audit-company-input">
                    Company Name (Optional for sample)
                  </label>
                  <input
                    id="audit-company-input"
                    type="text"
                    className="form-input"
                    placeholder="e.g. Apple Inc."
                    value={companyName}
                    onChange={(e) => setCompanyName(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label className="form-label" htmlFor="audit-ticker-input">
                    Short Ticker
                  </label>
                  <input
                    id="audit-ticker-input"
                    type="text"
                    className="form-input tabular-mono"
                    placeholder="e.g. AAPL"
                    value={ticker}
                    onChange={(e) => setTicker(e.target.value)}
                  />
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                <div className="form-field">
                  <label className="form-label" htmlFor="audit-period-input">
                    Quarter or Year
                  </label>
                  <input
                    id="audit-period-input"
                    type="text"
                    className="form-input"
                    placeholder="e.g. Q3 FY26"
                    value={fiscalPeriod}
                    onChange={(e) => setFiscalPeriod(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label className="form-label">Check Speed</label>
                  <div style={{ display: 'flex', gap: '0.4rem' }}>
                    <button
                      type="button"
                      className={`btn-editorial ${auditMode === 'thorough' ? 'btn-editorial-primary' : ''}`}
                      onClick={() => setAuditMode('thorough')}
                    >
                      Thorough
                    </button>
                    <button
                      type="button"
                      className={`btn-editorial ${auditMode === 'fast' ? 'btn-editorial-primary' : ''}`}
                      onClick={() => setAuditMode('fast')}
                    >
                      Fast
                    </button>
                  </div>
                </div>
              </div>

              <div
                style={{
                  padding: '0.85rem',
                  backgroundColor: 'var(--surface-subtle)',
                  border: '1px solid var(--border-e2)',
                  borderRadius: '8px',
                  marginBottom: '1rem',
                }}
              >
                <div className="form-label" style={{ marginBottom: '0.45rem' }}>
                  Drop In Your Files (Or leave empty to re-check our sample {DATASET_DESCRIPTORS[modalDataset].pillLabel} call)
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                  <div>
                    <label
                      htmlFor="upload-pdf-input"
                      style={{ fontSize: '0.75rem', color: 'var(--ink-secondary)', display: 'block' }}
                    >
                      Company PDF Report
                    </label>
                    <input
                      id="upload-pdf-input"
                      type="file"
                      accept=".pdf,application/pdf"
                      style={{ fontSize: '0.75rem', marginTop: '0.25rem', width: '100%' }}
                      onChange={(e) => setPdfFile(e.target.files?.[0] ?? null)}
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="upload-audio-input"
                      style={{ fontSize: '0.75rem', color: 'var(--ink-secondary)', display: 'block' }}
                    >
                      Call Audio (MP3 / WAV)
                    </label>
                    <input
                      id="upload-audio-input"
                      type="file"
                      accept="audio/*,.wav,.mp3,.m4a"
                      style={{ fontSize: '0.75rem', marginTop: '0.25rem', width: '100%' }}
                      onChange={(e) => setAudioFile(e.target.files?.[0] ?? null)}
                    />
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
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
                  {isRunningAudit ? <span className="e2-spinner" /> : <Play size={13} />}
                  <span>{isRunningAudit ? 'Checking…' : 'Start Fact-Check'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
};
