import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Database,
  ExternalLink,
  Loader2,
  LogIn,
  LogOut,
  Moon,
  Play,
  Plus,
  Search,
  SlidersHorizontal,
  Sparkles,
  Sun,
  X,
} from 'lucide-react';
import type { HaloTheme } from '../App';
import type { PrefilledAddCompanyRequest } from './CompanySearchOmnibar';
import {
  FilingVaultSearchModal,
  type FilingAttachmentSelection,
} from './FilingVaultSearchModal';
import type { FriendlyStateKind } from './FriendlyAnimojiState';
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
  addCompanyRequest?: PrefilledAddCompanyRequest | null;
}

const COMPANY_NAV_TABS: Array<{
  key: DatasetKey;
  companyShort: string;
  ticker: string;
  modalLabel: string;
}> = [
  { key: 'US_10Q', companyShort: 'HP Inc.', ticker: 'HPQ', modalLabel: 'US Form 10-Q' },
  { key: 'SEBI_LODR', companyShort: 'Infosys', ticker: 'INFY', modalLabel: 'India Quarterly' },
  { key: 'IPO_DRHP', companyShort: 'Fractal Analytics', ticker: 'FRAC', modalLabel: 'IPO Prospectus' },
];

const HALO_THEME_OPTIONS: Array<{ key: HaloTheme; label: string; kicker: string }> = [
  { key: 'G1', label: 'G1 Porcelain', kicker: 'Gemini Porcelain + Crown Halo' },
  { key: 'G2', label: 'G2 Orbital', kicker: 'Antigravity Orbital Daylight' },
  { key: 'G3', label: 'G3 Nebula Dark', kicker: 'Antigravity Dark + Nebula Halo' },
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
  addCompanyRequest = null,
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
  const [indicatorStyle, setIndicatorStyle] = useState<{ width: number; x: number }>({
    width: 0,
    x: 0,
  });

  const menuRef = useRef<HTMLDivElement | null>(null);
  const navRef = useRef<HTMLElement | null>(null);
  const pdfInputRef = useRef<HTMLInputElement | null>(null);
  const audioInputRef = useRef<HTMLInputElement | null>(null);

  const syncIndicator = useCallback(() => {
    const navEl = navRef.current;
    if (!navEl) return;
    const activeEl = navEl.querySelector<HTMLElement>('.ev2-nav-tab.is-active');
    if (!activeEl) {
      setIndicatorStyle({ width: 0, x: 0 });
      return;
    }
    setIndicatorStyle({
      width: activeEl.offsetWidth,
      x: activeEl.offsetLeft,
    });
  }, []);

  useLayoutEffect(() => {
    syncIndicator();
  }, [selectedDataset, previewState, report.company_name, syncIndicator]);

  useEffect(() => {
    window.addEventListener('resize', syncIndicator);
    return () => window.removeEventListener('resize', syncIndicator);
  }, [syncIndicator]);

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

  useEffect(() => {
    if (!addCompanyRequest) return;
    setModalDataset(addCompanyRequest.datasetKey ?? selectedDataset);
    setCompanyName(addCompanyRequest.companyName ?? '');
    setTicker(addCompanyRequest.ticker ?? '');
    if (addCompanyRequest.fiscalPeriod !== undefined) {
      setFiscalPeriod(addCompanyRequest.fiscalPeriod);
    }
    if (addCompanyRequest.pdfFile !== undefined) {
      setPdfFile(addCompanyRequest.pdfFile);
    }
    if (addCompanyRequest.audioFile !== undefined) {
      setAudioFile(addCompanyRequest.audioFile);
    }
    if (addCompanyRequest.source !== undefined) {
      setUseLiveSecFeed(addCompanyRequest.source === 'SEC_EDGAR_LIVE');
    }
    setSecFeedError(null);
    setIsSearchModalOpen(false);
    setIsModalOpen(true);
  }, [addCompanyRequest, selectedDataset]);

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
    const targetTicker = (ticker.trim() || 'HPQ').toUpperCase();
    // Immediately clear stale attached files from any prior company before network await
    setPdfFile(null);
    if (pdfInputRef.current) {
      pdfInputRef.current.value = '';
    }
    setAudioFile((prevAudio) => {
      if (!prevAudio) return null;
      if (prevAudio.name.toUpperCase().startsWith(`${targetTicker}_`)) {
        return prevAudio;
      }
      if (audioInputRef.current) {
        audioInputRef.current.value = '';
      }
      return null;
    });
    setUseLiveSecFeed(true);
    setIsFetchingSecFeed(true);
    setSecFeedError(null);
    try {
      const fetched = await lookupSecEdgarFiling(targetTicker);
      setSecFeedPreview(fetched);
      setModalDataset('US_10Q');
      setTicker(fetched.ticker);
      setCompanyName(fetched.companyName);
      setFiscalPeriod(fetched.fiscalPeriodLabel);
      setUseLiveSecFeed(true);

      const upperFetched = fetched.ticker.trim().toUpperCase();
      setAudioFile((prevAudio) => {
        if (!prevAudio) return null;
        if (upperFetched && prevAudio.name.toUpperCase().startsWith(`${upperFetched}_`)) {
          return prevAudio;
        }
        if (audioInputRef.current) {
          audioInputRef.current.value = '';
        }
        return null;
      });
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

  const activeKicker =
    HALO_THEME_OPTIONS.find((o) => o.key === haloTheme)?.kicker ??
    'Gemini Porcelain + Crown Halo';

  const traceHref =
    report.cloud_trace_url ||
    'https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328';

  return (
    <>
      <header className={`masthead-bar ${isScrolled ? 'is-scrolled' : ''}`}>
        <div className="ev2-header-inner">
          {/* Left: Option E v2 Square Mark + Wordmark + Kicker */}
          <div className="ev2-brand-group">
            <span className="ev2-mark" aria-hidden="true">
              <svg width="13" height="13" viewBox="0 0 16 16" fill="none">
                <rect x="2" y="3" width="2.5" height="10" fill="currentColor" />
                <rect x="6.75" y="1.5" width="2.5" height="13" fill="currentColor" />
                <rect x="11.5" y="5" width="2.5" height="8" fill="currentColor" />
              </svg>
            </span>
            <h1 className="brand-wordmark">MarginCall</h1>
            <span className="ev2-brand-sep" aria-hidden="true" />
            <span className="ev2-brand-kicker">{activeKicker}</span>
          </div>

          {/* Center: Company Calls with Sliding 2px Indicator */}
          <nav className="ev2-nav-tabs" ref={navRef} aria-label="Company Calls">
            {COMPANY_NAV_TABS.map((item) => {
              const active = selectedDataset === item.key && !previewState;
              const rawName =
                active && report.dataset_key === item.key && report.company_name
                  ? report.company_name
                      .replace(/\s+(Limited|Corporation|Corp\.|Incorporated|Inc\.)$/i, '')
                      .trim()
                  : item.companyShort;
              const displayCompany =
                rawName.length > 18 ? `${rawName.slice(0, 17).trimEnd()}…` : rawName;
              const displayTicker =
                active && report.dataset_key === item.key && report.ticker
                  ? report.ticker
                  : item.ticker;

              return (
                <button
                  key={item.key}
                  type="button"
                  data-testid={`dataset-pill-${item.key}`}
                  className={`ev2-nav-tab ${active ? 'is-active' : ''}`}
                  onClick={() => onSelectDataset(item.key)}
                >
                  <span>{displayCompany}</span>
                  <span className="ev2-nav-ticker tabular-mono">{displayTicker}</span>
                </button>
              );
            })}
            <div
              className="ev2-nav-indicator"
              style={{
                width: `${indicatorStyle.width}px`,
                transform: `translateX(${indicatorStyle.x}px)`,
              }}
            />
          </nav>

          {/* Right: Crisp Rectangular Studio Actions */}
          <div className="ev2-header-actions">
            <button
              type="button"
              data-testid="toggle-halo-theme"
              className="btn-editorial"
              aria-pressed={haloTheme === 'G3'}
              aria-label={
                haloTheme === 'G3'
                  ? 'Switch to G1 Porcelain Daylight theme'
                  : 'Switch to G3 Dark Nebula theme'
              }
              title={
                haloTheme === 'G3'
                  ? 'Switch to G1 Gemini Porcelain Daylight'
                  : 'Switch to G3 Antigravity Dark Nebula'
              }
              onClick={() => onChangeHaloTheme(haloTheme === 'G3' ? 'G1' : 'G3')}
            >
              {haloTheme === 'G3' ? <Sun size={13} /> : <Moon size={13} />}
              <span>{haloTheme === 'G3' ? 'Light' : 'Dark'}</span>
            </button>

            <button
              type="button"
              data-testid="open-filing-search-modal"
              className="btn-editorial"
              onClick={openSearchModal}
            >
              <Search size={14} />
              <span>Get Filings</span>
            </button>

            <button
              type="button"
              data-testid="open-run-audit-modal"
              className="btn-editorial"
              onClick={openRunModal}
              disabled={isRunningAudit}
            >
              {isRunningAudit ? <span className="e2-spinner" /> : <Plus size={14} />}
              <span>{isRunningAudit ? 'Checking Call…' : 'Add Company'}</span>
            </button>

            <button
              type="button"
              data-testid="open-live-copilot"
              className="btn-editorial btn-editorial-primary"
              onClick={onOpenCopilot}
            >
              <span className="e2-live-dot" aria-hidden="true" />
              <span>Ask About This Call</span>
            </button>

            <div className="details-popover-wrap" ref={menuRef}>
              <button
                type="button"
                data-testid="audit-details-menu-btn"
                className="btn-editorial btn-quiet"
                onClick={() => setIsMenuOpen((prev) => !prev)}
                title="Halo atmosphere presets, reading density, Cloud Trace & account"
              >
                <SlidersHorizontal size={13} />
                <span>More</span>
              </button>

              {isMenuOpen && (
                <div className="details-popover" role="dialog" aria-label="Studio Settings and Provenance">
                  <div style={{ fontWeight: 600, marginBottom: '8px', color: 'var(--ink-primary)' }}>
                    Report Status &amp; Studio Options
                  </div>

                  <div
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '6px',
                      paddingBottom: '12px',
                      borderBottom: '1px solid var(--border-1)',
                      color: 'var(--ink-secondary)',
                      fontSize: '12px',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span>Connection</span>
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
                    <div style={{ display: 'flex', gap: '8px', marginTop: '6px' }}>
                      <button
                        type="button"
                        className="btn-editorial"
                        style={{ flex: 1, justifyContent: 'center', fontSize: '11.5px', height: '30px' }}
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
                        style={{ fontSize: '11.5px', height: '30px' }}
                      >
                        Cloud Trace
                        <ExternalLink size={11} />
                      </a>
                    </div>
                  </div>

                  {/* Antigravity × Gemini Halo Atmosphere Presets & Density */}
                  <div style={{ padding: '11px 0', borderBottom: '1px solid var(--border-1)' }}>
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        marginBottom: '8px',
                      }}
                    >
                      <span style={{ fontSize: '11.5px', color: 'var(--ink-muted)', fontWeight: 600 }}>
                        Reading Density
                      </span>
                      <div className="density-inline-switch" role="group" aria-label="Menu density">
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
                    </div>
                    <div
                      style={{
                        fontSize: '11.5px',
                        color: 'var(--ink-muted)',
                        marginBottom: '6px',
                        fontWeight: 600,
                        display: 'flex',
                        alignItems: 'center',
                        gap: '5px',
                      }}
                    >
                      <Sparkles size={11} />
                      <span>Halo Atmosphere (G1 · G2 · G3)</span>
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '5px' }}>
                      {HALO_THEME_OPTIONS.map((opt) => (
                        <button
                          key={opt.key}
                          type="button"
                          data-testid={`halo-preset-${opt.key}`}
                          className={`feedback-tag-btn ${haloTheme === opt.key ? 'is-voted' : ''}`}
                          onClick={() => onChangeHaloTheme(opt.key)}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Account */}
                  <div style={{ paddingTop: '11px' }}>
                    <div style={{ fontSize: '11.5px', color: 'var(--ink-muted)', marginBottom: '6px' }}>
                      Account
                    </div>
                    {authSession.uid ? (
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                        <span className="tabular-mono" style={{ fontSize: '12px' }}>
                          {authSession.isAnonymous
                            ? `Guest (${authSession.uid.slice(0, 6)})`
                            : authSession.displayName || authSession.email || 'Signed In'}
                        </span>
                        <div style={{ display: 'flex', gap: '6px' }}>
                          {authSession.isAnonymous && authSession.firebaseReady && (
                            <button
                              type="button"
                              className="btn-editorial"
                              style={{ fontSize: '11.5px', height: '28px', padding: '0 8px' }}
                              onClick={() => void handleGoogleClick()}
                              disabled={isAuthBusy}
                            >
                              Google
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn-editorial"
                            style={{ fontSize: '11.5px', height: '28px', padding: '0 8px' }}
                            onClick={() => void onSignOut()}
                          >
                            <LogOut size={12} />
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div style={{ display: 'flex', gap: '6px' }}>
                        <button
                          type="button"
                          data-testid="guest-terminal-entry"
                          className="btn-editorial btn-editorial-primary"
                          style={{ flex: 1, justifyContent: 'center', fontSize: '11.5px', height: '30px' }}
                          onClick={() => void handleGuestClick()}
                          disabled={isAuthBusy}
                        >
                          Continue as Guest
                        </button>
                        <button
                          type="button"
                          data-testid="google-signin-button"
                          className="btn-editorial"
                          style={{ flex: 1, justifyContent: 'center', fontSize: '11.5px', height: '30px' }}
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

      {/* Check New Call Modal */}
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

            <form onSubmit={(e) => void handleModalSubmit(e)} className="modal-form-flex">
              <div className="sheet-panel-body">
              <div className="form-field">
                <label className="form-label">Report Type</label>
                <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                  {COMPANY_NAV_TABS.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      className={`btn-editorial ${modalDataset === item.key ? 'btn-editorial-primary' : ''}`}
                      onClick={() => setModalDataset(item.key)}
                    >
                      {item.modalLabel} ({DATASET_DESCRIPTORS[item.key].currencyHint})
                    </button>
                  ))}
                </div>
              </div>

              {/* Live SEC EDGAR XBRL / 10-Q / 10-K Regulatory Feed Panel */}
              <div
                data-testid="sec-edgar-feed-panel"
                style={{
                  padding: '0.8rem 0.9rem',
                  backgroundColor: 'var(--surface-2)',
                  border: '1px solid var(--border-1)',
                  borderRadius: '8px',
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
                      onChange={(e) => {
                        const next = e.target.checked;
                        setUseLiveSecFeed(next);
                        if (next) {
                          setPdfFile(null);
                          if (pdfInputRef.current) {
                            pdfInputRef.current.value = '';
                          }
                        }
                      }}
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
                    <span>{isFetchingSecFeed ? 'Fetching SEC EDGAR…' : 'Pull Live SEC EDGAR'}</span>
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
                      backgroundColor: 'var(--surface-elevated)',
                      border: '1px solid var(--border-1)',
                      borderRadius: '6px',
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
                    Short Ticker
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
                  padding: '13px',
                  backgroundColor: 'var(--surface-2)',
                  border: '1px solid var(--border-1)',
                  borderRadius: '8px',
                  marginBottom: '16px',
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
                    Official Filing PDF &amp; Call Audio (Or search &amp; attach directly above)
                  </div>
                  <button
                    type="button"
                    data-testid="open-search-from-audit-modal"
                    className="btn-editorial"
                    onClick={openSearchModal}
                  >
                    <Search size={13} />
                    <span>Browse &amp; Download Filings / Audio</span>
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
                      style={{ fontSize: '12px', color: 'var(--ink-secondary)', display: 'block' }}
                    >
                      Company PDF Report
                    </label>
                    <input
                      ref={pdfInputRef}
                      id="upload-pdf-input"
                      type="file"
                      accept=".pdf,application/pdf"
                      style={{ fontSize: '12px', marginTop: '4px', width: '100%' }}
                      onChange={(e) => setPdfFile(e.target.files?.[0] ?? null)}
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="upload-audio-input"
                      style={{ fontSize: '12px', color: 'var(--ink-secondary)', display: 'block' }}
                    >
                      Call Audio (MP3 / WAV)
                    </label>
                    <input
                      ref={audioInputRef}
                      id="upload-audio-input"
                      type="file"
                      accept="audio/*,.wav,.mp3,.m4a"
                      style={{ fontSize: '12px', marginTop: '4px', width: '100%' }}
                      onChange={(e) => setAudioFile(e.target.files?.[0] ?? null)}
                    />
                  </div>
                </div>
              </div>
              </div>

              <div className="modal-footer-bar">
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

      <FilingVaultSearchModal
        isOpen={isSearchModalOpen}
        onClose={() => setIsSearchModalOpen(false)}
        onAttachSelection={handleAttachFromVault}
      />
    </>
  );
};
