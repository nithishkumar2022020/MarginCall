import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  DiscrepancyCardList,
  type EvidenceDeskTab,
} from './components/DiscrepancyCardList';
import { ExecutiveCredibilityDial } from './components/ExecutiveCredibilityDial';
import {
  classifyFriendlyError,
  FriendlyAnimojiState,
  type FriendlyStateKind,
} from './components/FriendlyAnimojiState';
import { HistoricalDriftTimeline } from './components/HistoricalDriftTimeline';
import { InstitutionalHeader } from './components/InstitutionalHeader';
import { LiveVoiceCopilotDrawer } from './components/LiveVoiceCopilotDrawer';
import { PdfDeepViewer, type PdfJumpTarget } from './components/PdfDeepViewer';
import { PipelineGraphStepper } from './components/PipelineGraphStepper';
import { SandboxProofInspector } from './components/SandboxProofInspector';
import {
  WaveformAcousticPane,
  type AudioSeekRequest,
} from './components/WaveformAcousticPane';
import { useAuditPipeline } from './hooks/useAuditPipeline';
import {
  signInInstitutionalGoogle,
  signInTerminalGuest,
  signOutTerminalSession,
  subscribeToAuthSession,
  type TerminalSessionState,
} from './lib/firebase';
import {
  formatDecimalDisplay,
  type DensityMode,
  type DiscrepancyCard,
} from './types/vericall';

export type HaloTheme = 'G1xG2' | 'G1' | 'G2' | 'G3';

function detectInitialHaloTheme(): HaloTheme {
  if (typeof window === 'undefined') {
    return 'G1xG2';
  }
  const params = new URLSearchParams(window.location.search);
  const raw = (params.get('halo') || '').trim();
  if (raw === 'G1xG2' || raw === 'G1' || raw === 'G2' || raw === 'G3') {
    return raw;
  }
  const upper = raw.toUpperCase();
  if (upper === 'G1' || upper === 'G2' || upper === 'G3') {
    return upper as HaloTheme;
  }
  if (upper === 'DARK') {
    return 'G3';
  }
  return 'G1xG2';
}

function detectInitialPreviewState(): FriendlyStateKind | null {
  if (typeof window === 'undefined') {
    return null;
  }
  const pathname = window.location.pathname || '/';
  const params = new URLSearchParams(window.location.search);
  const explicit = (params.get('previewState') || '').toUpperCase();
  const validKinds: FriendlyStateKind[] = [
    'NOT_FOUND',
    'CORRUPT_FILE',
    'AUTH_FORBIDDEN',
    'PROMPT_BLOCKED',
    'NETWORK_HICCUP',
    'VOICE_SHY',
    'CLEAN_REPORT',
  ];
  if (validKinds.includes(explicit as FriendlyStateKind)) {
    return explicit as FriendlyStateKind;
  }
  if (pathname !== '/' && pathname !== '/index.html') {
    return 'NOT_FOUND';
  }
  return null;
}

export const App: React.FC = () => {
  const {
    selectedDataset,
    selectDataset,
    report,
    sourceMode,
    isLoadingInitial,
    isRunningAudit,
    pipelineError,
    clearPipelineError,
    runLiveAudit,
    submitFeedbackTag,
    votedKeys,
  } = useAuditPipeline();

  const [density, setDensity] = useState<DensityMode>('comfortable');
  const [haloTheme, setHaloTheme] = useState<HaloTheme>(detectInitialHaloTheme);
  const [isCopilotOpen, setIsCopilotOpen] = useState<boolean>(false);
  const [isPipelineDrawerOpen, setIsPipelineDrawerOpen] = useState<boolean>(false);
  const [deskTab, setDeskTab] = useState<EvidenceDeskTab>('pdf');
  const [focusedCardId, setFocusedCardId] = useState<string | null>(null);
  const [seekRequest, setSeekRequest] = useState<AudioSeekRequest | null>(null);
  const [isTransientSeeking, setIsTransientSeeking] = useState<boolean>(false);
  const [isHeaderScrolled, setIsHeaderScrolled] = useState<boolean>(false);
  const [previewState, setPreviewState] = useState<FriendlyStateKind | null>(
    detectInitialPreviewState,
  );
  const [pdfJumpTarget, setPdfJumpTarget] = useState<PdfJumpTarget>({
    page: 1,
    nonce: 0,
  });

  const progressBarRef = useRef<HTMLDivElement | null>(null);

  const [authSession, setAuthSession] = useState<TerminalSessionState>({
    uid: null,
    displayName: null,
    email: null,
    isAnonymous: false,
    isSimulatedLocalGuest: false,
    firebaseReady: false,
  });
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    const unsub = subscribeToAuthSession((_user, state) => {
      setAuthSession(state);
    });
    return () => unsub();
  }, []);

  useEffect(() => {
    document.body.dataset.haloTheme = haloTheme;
    return () => {
      delete document.body.dataset.haloTheme;
    };
  }, [haloTheme]);

  // Option E2 smooth scroll parallax & top progress bar
  useEffect(() => {
    let rafPending = false;
    const onScroll = () => {
      if (rafPending) return;
      rafPending = true;
      window.requestAnimationFrame(() => {
        rafPending = false;
        const sy = Math.max(0, window.scrollY || 0);
        const maxScroll = Math.max(
          1,
          document.documentElement.scrollHeight - window.innerHeight,
        );
        const ratio = Math.min(1, Math.max(0, sy / maxScroll));
        document.documentElement.style.setProperty('--scroll-y', `${sy.toFixed(1)}px`);
        setIsHeaderScrolled(sy > 8);
        if (progressBarRef.current) {
          progressBarRef.current.style.transform = `scaleX(${ratio.toFixed(4)})`;
        }
      });
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  // Sync first contradiction & filing page when switching company reports
  useEffect(() => {
    const firstCard = report.discrepancy_cards?.[0] ?? null;
    if (firstCard) {
      setFocusedCardId(firstCard.card_id);
      setDeskTab('pdf');
      setPdfJumpTarget({
        page: firstCard.filing_reality.page_number || 1,
        citationLabel: `${firstCard.filing_reality.statement_or_table} · Page ${firstCard.filing_reality.page_number}`,
        nonce: Date.now(),
      });
    } else {
      setFocusedCardId(null);
      setPdfJumpTarget({ page: 1, nonce: Date.now() });
    }
  }, [report.audit_id]);

  const pulseTransientLoader = useCallback(() => {
    setIsTransientSeeking(true);
    window.setTimeout(() => setIsTransientSeeking(false), 240);
  }, []);

  const activeCard = useMemo(() => {
    const list = report.discrepancy_cards || [];
    return list.find((c) => c.card_id === focusedCardId) ?? list[0] ?? null;
  }, [focusedCardId, report.discrepancy_cards]);

  const handleSelectCardEvidence = useCallback(
    (card: DiscrepancyCard, targetTab?: EvidenceDeskTab) => {
      setFocusedCardId(card.card_id);
      if (targetTab) {
        setDeskTab(targetTab);
      }
      pulseTransientLoader();
      setSeekRequest({
        seconds: card.audio_claim.audio_timestamp_sec,
        cardId: card.card_id,
        autoplay: false,
        nonce: Date.now(),
      });
      setPdfJumpTarget({
        page: card.filing_reality.page_number,
        citationLabel: `${card.filing_reality.statement_or_table} · Page ${card.filing_reality.page_number}`,
        nonce: Date.now(),
      });
    },
    [pulseTransientLoader],
  );

  const handlePlayAudioAtSec = useCallback(
    (seconds: number, cardId?: string) => {
      if (cardId) {
        setFocusedCardId(cardId);
      }
      pulseTransientLoader();
      setSeekRequest({
        seconds,
        cardId,
        autoplay: false,
        nonce: Date.now(),
      });
    },
    [pulseTransientLoader],
  );

  const handleJumpPdfPage = useCallback(
    (page: number, citationLabel?: string, cardId?: string) => {
      if (cardId) {
        setFocusedCardId(cardId);
      }
      setDeskTab('pdf');
      setPdfJumpTarget({
        page: Math.min(250, Math.max(1, page)),
        citationLabel,
        nonce: Date.now(),
      });
    },
    [],
  );

  const handleOpenEvidenceTab = useCallback(
    (tab: EvidenceDeskTab, card: DiscrepancyCard) => {
      setFocusedCardId(card.card_id);
      setDeskTab(tab);
      if (tab === 'pdf') {
        setPdfJumpTarget({
          page: card.filing_reality.page_number,
          citationLabel: `${card.filing_reality.statement_or_table} · Page ${card.filing_reality.page_number}`,
          nonce: Date.now(),
        });
      }
    },
    [],
  );

  const handleSignInGuest = useCallback(async () => {
    setAuthError(null);
    try {
      const next = await signInTerminalGuest();
      setAuthSession(next);
    } catch (err) {
      setAuthError((err as Error).message || 'Guest session sign-in failed.');
    }
  }, []);

  const handleSignInGoogle = useCallback(async () => {
    setAuthError(null);
    try {
      const next = await signInInstitutionalGoogle();
      setAuthSession(next);
    } catch (err) {
      setAuthError((err as Error).message || 'Google Sign-In failed.');
    }
  }, []);

  const handleSignOut = useCallback(async () => {
    setAuthError(null);
    await signOutTerminalSession();
    setAuthSession((prev) => ({
      ...prev,
      uid: null,
      displayName: null,
      email: null,
      isAnonymous: false,
      isSimulatedLocalGuest: false,
    }));
  }, []);

  const resetToHomeSummary = useCallback(() => {
    setPreviewState(null);
    clearPipelineError();
    setAuthError(null);
    if (
      typeof window !== 'undefined' &&
      window.location.pathname !== '/' &&
      window.location.pathname !== '/index.html'
    ) {
      window.history.pushState({}, '', '/');
    }
  }, [clearPipelineError]);

  const driftCount = activeCard?.historical_drift?.length ?? 0;
  const isKineticActive = isRunningAudit || isLoadingInitial || isTransientSeeking;

  // Determine if a full-screen Memoji error state or inline friendly banner is active
  const fullScreenFriendlyError = useMemo(() => {
    if (previewState === 'NOT_FOUND') {
      const badPath =
        typeof window !== 'undefined' && window.location.pathname !== '/'
          ? window.location.pathname
          : '/missing-page';
      return classifyFriendlyError(
        `Requested path '${badPath}' does not exist`,
        'NOT_FOUND',
      );
    }
    if (previewState === 'CORRUPT_FILE') {
      return classifyFriendlyError(
        'Uploaded PDF or audio file was blank, corrupted, or unsupported',
        'CORRUPT_FILE',
      );
    }
    if (previewState === 'AUTH_FORBIDDEN') {
      return classifyFriendlyError(
        '403 Private audit requires owner sign-in credentials',
        'AUTH_FORBIDDEN',
      );
    }
    if (previewState === 'PROMPT_BLOCKED') {
      return classifyFriendlyError(
        'Model Armor prompt safety filter blocked override request',
        'PROMPT_BLOCKED',
      );
    }
    return null;
  }, [previewState]);

  const inlineFriendlyBanner = useMemo(() => {
    if (previewState === 'NETWORK_HICCUP') {
      return classifyFriendlyError(
        'Temporary network interruption reaching live stream',
        'NETWORK_HICCUP',
      );
    }
    if (previewState === 'VOICE_SHY') {
      return classifyFriendlyError(
        'Microphone access off or live voice channel disconnected',
        'VOICE_SHY',
      );
    }
    if (pipelineError) {
      return classifyFriendlyError(pipelineError);
    }
    if (authError) {
      return classifyFriendlyError(authError, 'AUTH_FORBIDDEN');
    }
    return null;
  }, [authError, pipelineError, previewState]);

  const effectiveReport = useMemo(() => {
    if (previewState === 'CLEAN_REPORT') {
      return {
        ...report,
        executive_credibility_index: 96,
        discrepancy_cards: [],
      };
    }
    return report;
  }, [previewState, report]);

  return (
    <div
      className="theme-paper editorial-shell"
      data-density={density}
      data-halo-theme={haloTheme}
      data-testid="editorial-sheet-root"
    >
      {/* Antigravity × Gemini Top-Horizon Crown Aura, Orbital Limb & Constellation Grid */}
      <div className="e2-backdrop" aria-hidden="true">
        <div className="e2-bg-wash" />
        <div className="e2-bg-grid" />
        <svg
          className="e2-ag-orbit"
          viewBox="0 0 1440 340"
          fill="none"
          preserveAspectRatio="none"
        >
          <defs>
            <linearGradient id="mc-orbit-rim-a" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#4285f4" stopOpacity="0" />
              <stop offset="28%" stopColor="#4285f4" stopOpacity="0.28" />
              <stop offset="52%" stopColor="#8b5cf6" stopOpacity="0.32" />
              <stop offset="76%" stopColor="#06b6d4" stopOpacity="0.26" />
              <stop offset="100%" stopColor="#06b6d4" stopOpacity="0" />
            </linearGradient>
            <linearGradient id="mc-orbit-rim-b" x1="15%" y1="0%" x2="85%" y2="0%">
              <stop offset="0%" stopColor="#38bdf8" stopOpacity="0" />
              <stop offset="50%" stopColor="#38bdf8" stopOpacity="0.18" />
              <stop offset="100%" stopColor="#8b5cf6" stopOpacity="0" />
            </linearGradient>
          </defs>
          <ellipse
            cx="720"
            cy="-300"
            rx="920"
            ry="510"
            stroke="url(#mc-orbit-rim-a)"
            strokeWidth="1.4"
          />
          <ellipse
            cx="720"
            cy="-250"
            rx="670"
            ry="380"
            stroke="url(#mc-orbit-rim-b)"
            strokeWidth="1"
            strokeDasharray="4 7"
          />
          <circle className="e2-mote m1" cx="310" cy="148" r="2.4" fill="#4285f4" />
          <circle className="e2-mote m2" cx="690" cy="188" r="2.1" fill="#8b5cf6" />
          <circle className="e2-mote m3" cx="1060" cy="156" r="2.4" fill="#06b6d4" />
          <circle className="e2-mote m2" cx="1220" cy="112" r="1.8" fill="#38bdf8" />
        </svg>
      </div>

      {/* Kinetic Top Loading Bar & Scroll Progress */}
      <div className={`e2-kinetic-loader ${isKineticActive ? 'is-active' : ''}`} aria-hidden="true" />
      <div className="e2-scroll-progress" aria-hidden="true">
        <div className="e2-scroll-progress-bar" ref={progressBarRef} />
      </div>

      {/* Option E2 Architectural Top Command Header */}
      <InstitutionalHeader
        report={effectiveReport}
        selectedDataset={selectedDataset}
        onSelectDataset={(ds) => {
          setPreviewState(null);
          pulseTransientLoader();
          selectDataset(ds);
        }}
        density={density}
        onChangeDensity={setDensity}
        haloTheme={haloTheme}
        onChangeHaloTheme={setHaloTheme}
        sourceMode={sourceMode}
        isRunningAudit={isRunningAudit}
        isScrolled={isHeaderScrolled}
        onRunAudit={runLiveAudit}
        onOpenCopilot={() => setIsCopilotOpen(true)}
        onTogglePipelineDrawer={() => setIsPipelineDrawerOpen((prev) => !prev)}
        isPipelineDrawerOpen={isPipelineDrawerOpen}
        authSession={authSession}
        onSignInGuest={handleSignInGuest}
        onSignInGoogle={handleSignInGoogle}
        onSignOut={handleSignOut}
        previewState={previewState}
        onSelectPreviewState={setPreviewState}
      />

      {/* Collapsible Friendly Verification Progress */}
      <PipelineGraphStepper
        events={report.pipeline_events || []}
        criticPassesCompleted={report.critic_passes_completed || 1}
        isRunning={isRunningAudit}
        isOpenWhenIdle={isPipelineDrawerOpen}
        onClose={() => setIsPipelineDrawerOpen(false)}
      />

      {/* Friendly Non-Techie Inline Banner (With Steady-Head Memoji + [CODE: reason]) */}
      {inlineFriendlyBanner && !fullScreenFriendlyError && (
        <FriendlyAnimojiState
          compactBanner
          info={inlineFriendlyBanner}
          primaryActionLabel="Got It"
          onPrimaryAction={resetToHomeSummary}
        />
      )}

      {/* Full-Screen Friendly Memoji Error State (404 / Broken File / Private Report / Safety Whistle) */}
      {fullScreenFriendlyError ? (
        <FriendlyAnimojiState
          info={fullScreenFriendlyError}
          primaryActionLabel="Take Me Back Home"
          onPrimaryAction={resetToHomeSummary}
          secondaryActionLabel="Browse Sample Calls"
          onSecondaryAction={() => {
            resetToHomeSummary();
            selectDataset(selectedDataset === 'US_10Q' ? 'SEBI_LODR' : 'US_10Q');
          }}
        />
      ) : (
        /* Full-Width Two-Zone Option E2 Workspace */
        <main className="fullbleed-workspace">
          {/* LEFT ZONE: Option E2 Frosted Verdict Hero + Elevated Finding Cards */}
          <div className="editorial-report-pane">
            <ExecutiveCredibilityDial report={effectiveReport} />

            <DiscrepancyCardList
              report={effectiveReport}
              focusedCardId={focusedCardId}
              onSelectCardEvidence={handleSelectCardEvidence}
              onPlayAudioAtSec={handlePlayAudioAtSec}
              onJumpPdfPage={handleJumpPdfPage}
              onOpenEvidenceTab={handleOpenEvidenceTab}
              onSubmitFeedbackTag={submitFeedbackTag}
              votedKeys={votedKeys}
              onResetCleanPreview={
                previewState === 'CLEAN_REPORT' ? resetToHomeSummary : undefined
              }
            />

            <footer className="e2-scroll-end-seal">
              <span>
                MarginCall · Every number double-checked directly against the official company filing
              </span>
              {activeCard?.verified_math?.sha256_proof_hash && (
                <span className="tabular-mono">
                  Receipt #{activeCard.verified_math.sha256_proof_hash.slice(0, 10).toUpperCase()}
                </span>
              )}
            </footer>
          </div>

          {/* RIGHT ZONE: Sticky Full-Height Source Evidence Desk */}
          <aside className="evidence-desk-pane" aria-label="Synchronized Source Evidence">
            <div className="desk-top-header">
              <div className="section-step-title">
                <span className="step-badge tabular-mono">2</span>
                <span>Source Evidence — Call Audio &amp; Official Report</span>
              </div>

              {activeCard && (
                <span
                  className="tabular-mono"
                  style={{ fontSize: '0.74rem', color: 'var(--ink-secondary)' }}
                >
                  {activeCard.metric_name} · {activeCard.audio_claim.timestamp_mm_ss} · p.{' '}
                  {activeCard.filing_reality.page_number}
                </span>
              )}
            </div>

            <WaveformAcousticPane
              report={effectiveReport}
              seekRequest={seekRequest}
              focusedCardId={focusedCardId}
              onSelectCard={(card) => handleSelectCardEvidence(card)}
              isDark={haloTheme === 'G3'}
            />

            <div className="desk-tabs-bar" role="tablist" aria-label="Evidence Views">
              <div className="desk-tabs-list">
                <button
                  type="button"
                  role="tab"
                  aria-selected={deskTab === 'pdf'}
                  data-testid="desk-tab-pdf"
                  className={`desk-tab ${deskTab === 'pdf' ? 'is-active' : ''}`}
                  onClick={() => setDeskTab('pdf')}
                >
                  Official Filing PDF (Page {pdfJumpTarget.page})
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={deskTab === 'history'}
                  data-testid="desk-tab-history"
                  className={`desk-tab ${deskTab === 'history' ? 'is-active' : ''}`}
                  onClick={() => setDeskTab('history')}
                >
                  Past Quarters{driftCount > 0 ? ` (${driftCount})` : ''}
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={deskTab === 'proof'}
                  data-testid="desk-tab-proof"
                  className={`desk-tab ${deskTab === 'proof' ? 'is-active' : ''}`}
                  onClick={() => setDeskTab('proof')}
                >
                  Calculation &amp; Audit Proof
                </button>
              </div>
            </div>

            <div className="desk-tab-panel">
              {deskTab === 'pdf' && (
                <PdfDeepViewer
                  report={effectiveReport}
                  jumpTarget={pdfJumpTarget}
                  onManualPageChange={(nextPage) => handleJumpPdfPage(nextPage)}
                />
              )}

              {deskTab === 'history' && activeCard && (
                <HistoricalDriftTimeline
                  matches={activeCard.historical_drift}
                  currentPeriodLabel={effectiveReport.fiscal_period}
                  currentClaimSummary={`${activeCard.audio_claim.speaker_role} claimed "${activeCard.audio_claim.claimed_value_raw}", whereas the filing reports ${formatDecimalDisplay(
                    activeCard.filing_reality.current_period_value,
                  )} (${activeCard.filing_reality.unit}).`}
                />
              )}

              {deskTab === 'proof' && activeCard && (
                <SandboxProofInspector
                  verifiedMath={activeCard.verified_math}
                  report={effectiveReport}
                  testIdPrefix="desk-proof-toggle-"
                />
              )}
            </div>
          </aside>
        </main>
      )}

      {/* Slide-Over Voice & Text Assistant Drawer */}
      <LiveVoiceCopilotDrawer
        isOpen={isCopilotOpen}
        onClose={() => setIsCopilotOpen(false)}
        report={effectiveReport}
        onJumpPdfPage={(page, label) => handleJumpPdfPage(page, label)}
        onSeekAudioSec={(sec) => handlePlayAudioAtSec(sec)}
      />
    </div>
  );
};

export default App;
