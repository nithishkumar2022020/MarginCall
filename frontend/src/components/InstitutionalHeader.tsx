import React, { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Database,
  ExternalLink,
  FileUp,
  Loader2,
  LogIn,
  LogOut,
  Mic,
  Play,
  Search,
  SlidersHorizontal,
  X,
} from 'lucide-react';
import {
  FilingVaultSearchModal,
  type FilingAttachmentSelection,
} from './FilingVaultSearchModal';
import {
  lookupSecEdgarFiling,
  type LedgerSourceMode,
  type RunAuditParams,
  type SecEdgarLookupResult,
} from '../hooks/useAuditPipeline';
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
  onTogglePipelineDrawer: () => void;
  isPipelineDrawerOpen: boolean;
  authSession: TerminalSessionState;
  onSignInGuest: () => Promise<void>;
  onSignInGoogle: () => Promise<void>;
  onSignOut: () => Promise<void>;
  authError: string | null;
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
  onTogglePipelineDrawer,
  isPipelineDrawerOpen,
  authSession,
  onSignInGuest,
  onSignInGoogle,
  onSignOut,
  authError,
}) => {
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isSearchModalOpen, setIsSearchModalOpen] = useState(false);
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const [modalDataset, setModalDataset] = useState<DatasetKey>(selectedDataset);
  const [auditMode, setAuditMode] = useState<'fast' | 'thorough'>('thorough');
  const [companyName, setCompanyName] = useState('');
  const [ticker, setTicker] = useState('');
  const [fiscalPeriod, setFiscalPeriod] = useState('');
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [useLiveSecFeed, setUseLiveSecFeed] = useState<boolean>(false);
  const [secFeedPreview, setSecFeedPreview] = useState<SecEdgarLookupResult | null>(null);
  const [isFetchingSecFeed, setIsFetchingSecFeed] = useState<boolean>(false);
  const [secFeedError, setSecFeedError] = useState<string | null>(null);
  const [isAuthBusy, setIsAuthBusy] = useState(false);

  const menuRef = useRef<HTMLDivElement | null>(null);
  const pdfInputRef = useRef<HTMLInputElement | null>(null);
  const audioInputRef = useRef<HTMLInputElement | null>(null);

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
    setSecFeedError(null);
    setIsSearchModalOpen(false);
    setIsModalOpen(true);
  };

  const openSearchModal = () => {
    setIsModalOpen(false);
    setIsMenuOpen(false);
    setIsSearchModalOpen(true);
  };

  const handleAttachFromVault = (selection: FilingAttachmentSelection) => {
    setModalDataset(selection.datasetKey);
    setCompanyName(selection.companyName);
    setTicker(selection.ticker);
    setFiscalPeriod(selection.fiscalPeriod);
    setPdfFile(selection.pdfFile);
    setAudioFile(selection.audioFile);
    setUseLiveSecFeed(selection.source === 'SEC_EDGAR_LIVE');
    setSecFeedError(null);
    setIsSearchModalOpen(false);
    setIsModalOpen(true);
  };

  const handleFetchSecEdgar = async () => {
    setIsFetchingSecFeed(true);
    setSecFeedError(null);
    try {
      const targetTicker = ticker.trim() || 'HPQ';
      const fetched = await lookupSecEdgarFiling(targetTicker);
      setSecFeedPreview(fetched);
      setModalDataset('US_10Q');
      setTicker(fetched.ticker);
      setCompanyName(fetched.companyName);
      setFiscalPeriod(fetched.fiscalPeriodLabel);
      setUseLiveSecFeed(true);
    } catch (err) {
      setSecFeedError(
        (err as Error).message || 'Unable to fetch SEC EDGAR submission feed.',
      );
    } finally {
      setIsFetchingSecFeed(false);
    }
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
      useLiveSecFeed,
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
      <header className="masthead-bar">
        <div className="masthead-inner">
          {/* Left: Authentic Editorial Wordmark + Flush Underline Company Tabs */}
          <div className="masthead-left">
            <div className="brand-lockup">
              <h1 className="brand-wordmark">MarginCall</h1>
              <span className="brand-divider" aria-hidden="true" />
              <span className="brand-tagline">
                Earnings Call vs. Official Filing Check
              </span>
            </div>

            <nav className="report-nav-tabs" aria-label="Company Audit Reports">
              {REPORT_NAV_ITEMS.map((item) => {
                const active = selectedDataset === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    data-testid={`dataset-pill-${item.key}`}
                    className={`report-tab ${active ? 'is-active' : ''}`}
                    onClick={() => onSelectDataset(item.key)}
                  >
                    <span>{item.label}</span>
                    <span className="report-tab-sub">({item.subLabel})</span>
                  </button>
                );
              })}
            </nav>
          </div>

          {/* Right: Clean, Uncluttered Human Actions + Visible Reading Density Toggle */}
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
              data-testid="open-filing-search-modal"
              className="btn-editorial"
              onClick={openSearchModal}
            >
              <Search size={14} />
              Get Filings
            </button>

            <button
              type="button"
              data-testid="open-run-audit-modal"
              className="btn-editorial"
              onClick={openRunModal}
              disabled={isRunningAudit}
            >
              <FileUp size={14} />
              {isRunningAudit ? 'Auditing…' : 'Audit New Call'}
            </button>

            <button
              type="button"
              data-testid="open-live-copilot"
              className="btn-editorial btn-editorial-primary"
              onClick={onOpenCopilot}
            >
              <Mic size={14} />
              Ask Voice Assistant
            </button>

            {/* Tucked Audit Provenance, Reading Density & Account Popover */}
            <div className="details-popover-wrap" ref={menuRef}>
              <button
                type="button"
                data-testid="audit-details-menu-btn"
                className="btn-editorial btn-quiet"
                onClick={() => setIsMenuOpen((prev) => !prev)}
                title="Verification details, reading density, and account"
              >
                <SlidersHorizontal size={14} />
                <span>Details</span>
              </button>

              {isMenuOpen && (
                <div className="details-popover" role="dialog" aria-label="Audit Verification & Display Settings">
                  <div style={{ fontWeight: 600, marginBottom: '0.5rem', color: 'var(--ink-primary)' }}>
                    Audit Verification &amp; Display
                  </div>

                  <div
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '0.4rem',
                      paddingBottom: '0.75rem',
                      borderBottom: '1px solid var(--border-hairline)',
                      color: 'var(--ink-secondary)',
                      fontSize: '0.76rem',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span>Data Connection</span>
                      <strong style={{ color: 'var(--ink-primary)' }}>
                        {sourceMode === 'LIVE_FIRESTORE'
                          ? 'Live Cloud Sync'
                          : sourceMode === 'LIVE_REST'
                            ? 'Live Server'
                            : 'Verified Snapshot'}
                      </strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: '0.5rem' }}>
                      <span>Regulatory Registry</span>
                      <strong style={{ color: 'var(--ink-primary)', textAlign: 'right' }}>
                        SEC EDGAR XBRL · NSE/BSE Reg 33 · SEBI ICDR
                      </strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span>Document Security Scan</span>
                      <strong className="tabular-mono" style={{ color: 'var(--ink-primary)' }}>
                        {report.model_armor_status || 'CLEAN'}
                      </strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span>Compliance Review Passes</span>
                      <strong className="tabular-mono" style={{ color: 'var(--ink-primary)' }}>
                        {report.critic_passes_completed || 1} verified
                      </strong>
                    </div>
                    <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.35rem' }}>
                      <button
                        type="button"
                        className="btn-editorial"
                        style={{ flex: 1, justifyContent: 'center', fontSize: '0.74rem' }}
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
                        style={{ fontSize: '0.74rem' }}
                      >
                        Cloud Trace
                        <ExternalLink size={11} />
                      </a>
                    </div>
                  </div>

                  {/* Account / Session */}
                  <div style={{ paddingTop: '0.75rem' }}>
                    <div style={{ fontSize: '0.74rem', color: 'var(--ink-muted)', marginBottom: '0.4rem' }}>
                      Reviewer Session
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
                              style={{ fontSize: '0.72rem', padding: '0.28rem 0.55rem' }}
                              onClick={() => void handleGoogleClick()}
                              disabled={isAuthBusy}
                            >
                              Google
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn-editorial"
                            style={{ fontSize: '0.72rem', padding: '0.28rem 0.55rem' }}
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
                          style={{ flex: 1, justifyContent: 'center', fontSize: '0.74rem' }}
                          onClick={() => void handleGuestClick()}
                          disabled={isAuthBusy}
                        >
                          Guest Session
                        </button>
                        <button
                          type="button"
                          data-testid="google-signin-button"
                          className="btn-editorial"
                          style={{ flex: 1, justifyContent: 'center', fontSize: '0.74rem' }}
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

        {authError && (
          <div
            style={{
              backgroundColor: 'var(--sev-high-bg)',
              borderTop: '1px solid var(--sev-high-border)',
              color: 'var(--sev-high-text)',
              fontSize: '0.76rem',
              padding: '0.35rem var(--gutter-x)',
              textAlign: 'center',
            }}
          >
            {authError}
          </div>
        )}
      </header>

      {/* Clean Upload / Run New Audit Modal */}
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
                <div className="sheet-panel-kicker">New Call vs. Filing Check</div>
                <h2 id="run-audit-modal-title" className="sheet-panel-title">
                  Audit an Earnings Call Against Its Official Filing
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
                <label className="form-label">Filing Format</label>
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

              {/* Live SEC EDGAR XBRL / 10-Q / 10-K Regulatory Feed Panel */}
              <div
                data-testid="sec-edgar-feed-panel"
                style={{
                  padding: '0.8rem 0.9rem',
                  backgroundColor: 'var(--bg-canvas)',
                  border: '1px solid var(--border-hairline)',
                  borderRadius: '3px',
                  marginBottom: '0.9rem',
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: '0.5rem',
                    marginBottom: '0.45rem',
                  }}
                >
                  <span
                    className="form-label"
                    style={{
                      marginBottom: 0,
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '0.35rem',
                      color: 'var(--ink-primary)',
                    }}
                  >
                    <Database size={13} />
                    Live SEC EDGAR Regulatory Feed (data.sec.gov · XBRL US-GAAP)
                  </span>

                  <label
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '0.35rem',
                      fontSize: '0.74rem',
                      fontWeight: 500,
                      color: 'var(--ink-secondary)',
                      cursor: 'pointer',
                    }}
                  >
                    <input
                      type="checkbox"
                      data-testid="use-live-sec-feed-toggle"
                      checked={useLiveSecFeed}
                      onChange={(e) => setUseLiveSecFeed(e.target.checked)}
                    />
                    <span>Pull live SEC EDGAR filing on run</span>
                  </label>
                </div>

                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    gap: '0.45rem',
                    alignItems: 'center',
                  }}
                >
                  <input
                    type="text"
                    data-testid="sec-edgar-ticker-input"
                    aria-label="SEC EDGAR Ticker Symbol"
                    className="form-input tabular-mono"
                    style={{ flex: '1 1 130px', minWidth: 0 }}
                    placeholder="Ticker (e.g. HPQ, NVDA, AAPL)"
                    value={ticker}
                    onChange={(e) => setTicker(e.target.value)}
                  />
                  <button
                    type="button"
                    data-testid="sec-edgar-fetch-btn"
                    className="btn-editorial"
                    onClick={() => void handleFetchSecEdgar()}
                    disabled={isFetchingSecFeed}
                  >
                    {isFetchingSecFeed ? <Loader2 size={13} /> : <Database size={13} />}
                    {isFetchingSecFeed ? 'Fetching SEC EDGAR…' : 'Pull Live SEC EDGAR'}
                  </button>
                </div>

                {secFeedError && (
                  <div
                    role="alert"
                    style={{
                      marginTop: '0.45rem',
                      fontSize: '0.74rem',
                      color: 'var(--sev-critical-text)',
                    }}
                  >
                    {secFeedError}
                  </div>
                )}

                {secFeedPreview && (
                  <div
                    style={{
                      marginTop: '0.6rem',
                      padding: '0.55rem 0.65rem',
                      backgroundColor: 'var(--surface-primary)',
                      border: '1px solid var(--border-hairline)',
                      borderRadius: '3px',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        flexWrap: 'wrap',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: '0.4rem',
                        marginBottom: '0.35rem',
                        fontSize: '0.75rem',
                      }}
                    >
                      <strong>
                        {secFeedPreview.companyName} ({secFeedPreview.ticker})
                      </strong>
                      <a
                        href={secFeedPreview.secFilingUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="tabular-mono"
                        style={{
                          fontSize: '0.72rem',
                          color: 'var(--ink-primary)',
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '3px',
                        }}
                      >
                        sec.gov Filing <ExternalLink size={11} />
                      </a>
                    </div>

                    <table className="clean-kv-table statutory-table">
                      <tbody>
                        <tr>
                          <th>SEC CIK / Form</th>
                          <td className="tabular-mono num">
                            CIK {secFeedPreview.cik || '—'} · Form {secFeedPreview.form}
                          </td>
                        </tr>
                        <tr>
                          <th>Filing Date / Accession</th>
                          <td className="tabular-mono num">
                            {secFeedPreview.filingDate || '—'}
                            {secFeedPreview.accessionNumber
                              ? ` · ${secFeedPreview.accessionNumber}`
                              : ''}
                          </td>
                        </tr>
                        <tr>
                          <th>XBRL GAAP Revenue</th>
                          <td className="tabular-mono num">{secFeedPreview.revenueSummary}</td>
                        </tr>
                        <tr>
                          <th>XBRL Gross Margin / Profit</th>
                          <td className="tabular-mono num">{secFeedPreview.grossMarginSummary}</td>
                        </tr>
                        <tr>
                          <th>XBRL Operating Income</th>
                          <td className="tabular-mono num">
                            {secFeedPreview.operatingIncomeSummary}
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="modal-two-col-grid">
                <div className="form-field">
                  <label className="form-label" htmlFor="audit-company-input">
                    Company Name
                  </label>
                  <input
                    id="audit-company-input"
                    type="text"
                    className="form-input"
                    placeholder="e.g. HP Inc."
                    value={companyName}
                    onChange={(e) => setCompanyName(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label className="form-label" htmlFor="audit-ticker-input">
                    Ticker Symbol
                  </label>
                  <input
                    id="audit-ticker-input"
                    type="text"
                    className="form-input tabular-mono"
                    placeholder="e.g. HPQ"
                    value={ticker}
                    onChange={(e) => setTicker(e.target.value)}
                  />
                </div>
              </div>

              <div className="modal-two-col-grid">
                <div className="form-field">
                  <label className="form-label" htmlFor="audit-period-input">
                    Reporting Period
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
                  <label className="form-label">Review Depth</label>
                  <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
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
                  backgroundColor: 'var(--bg-canvas)',
                  border: '1px solid var(--border-hairline)',
                  borderRadius: '3px',
                  marginBottom: '1rem',
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: '0.5rem',
                    marginBottom: '0.55rem',
                  }}
                >
                  <div className="form-label" style={{ marginBottom: 0 }}>
                    Statutory Filing &amp; Call Audio (Optional if using Live SEC EDGAR Feed or Verified Registry Filing)
                  </div>
                  <button
                    type="button"
                    data-testid="open-search-from-audit-modal"
                    className="btn-editorial"
                    onClick={openSearchModal}
                  >
                    <Search size={13} />
                    Browse &amp; Download Filings / Audio
                  </button>
                </div>

                {(pdfFile || audioFile) && (
                  <div className="attached-files-strip">
                    {pdfFile && (
                      <span
                        data-testid="attached-pdf-badge"
                        className="attached-file-badge tabular-mono"
                      >
                        <span>Attached: {pdfFile.name}</span>
                        <button
                          type="button"
                          className="attached-file-clear-btn"
                          aria-label="Detach attached PDF"
                          onClick={() => {
                            setPdfFile(null);
                            if (pdfInputRef.current) {
                              pdfInputRef.current.value = '';
                            }
                          }}
                        >
                          ×
                        </button>
                      </span>
                    )}
                    {audioFile && (
                      <span
                        data-testid="attached-audio-badge"
                        className="attached-file-badge tabular-mono"
                      >
                        <span>Attached: {audioFile.name}</span>
                        <button
                          type="button"
                          className="attached-file-clear-btn"
                          aria-label="Detach attached audio"
                          onClick={() => {
                            setAudioFile(null);
                            if (audioInputRef.current) {
                              audioInputRef.current.value = '';
                            }
                          }}
                        >
                          ×
                        </button>
                      </span>
                    )}
                  </div>
                )}

                <div className="modal-two-col-grid">
                  <div>
                    <label
                      htmlFor="upload-pdf-input"
                      style={{ fontSize: '0.75rem', color: 'var(--ink-secondary)', display: 'block' }}
                    >
                      Official Filing PDF
                    </label>
                    <input
                      ref={pdfInputRef}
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
                      Call Recording (MP3 / WAV)
                    </label>
                    <input
                      ref={audioInputRef}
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
                  <Play size={13} />
                  {isRunningAudit ? 'Running Audit…' : 'Start Audit'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <FilingVaultSearchModal
        isOpen={isSearchModalOpen}
        onClose={() => setIsSearchModalOpen(false)}
        onAttachSelection={handleAttachFromVault}
      />
    </>
  );
};
