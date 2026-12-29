import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Play, ThumbsUp } from 'lucide-react';
import { CompanyFilingBriefView } from './components/CompanyFilingBriefView';
import {
  CompanySearchOmnibar,
  type PrefilledAddCompanyRequest,
} from './components/CompanySearchOmnibar';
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
import { GrillMeIntakeWizard } from './components/GrillMeIntakeWizard';
import { HistoricalDriftTimeline } from './components/HistoricalDriftTimeline';
import { InstitutionalHeader } from './components/InstitutionalHeader';
import { LiveFilingsFeedLanding } from './components/LiveFilingsFeedLanding';
import { LiveVoiceCopilotDrawer } from './components/LiveVoiceCopilotDrawer';
import { PdfDeepViewer, type PdfJumpTarget } from './components/PdfDeepViewer';
import { PipelineGraphStepper } from './components/PipelineGraphStepper';
import { SandboxProofInspector } from './components/SandboxProofInspector';
import {
  WaveformAcousticPane,
  type AudioSeekRequest,
} from './components/WaveformAcousticPane';
import {
  fetchAutoPreparePlan,
  fetchFilingBlobAsFile,
  triggerBrowserFileDownload,
  useAuditPipeline,
} from './hooks/useAuditPipeline';
import {
  ensureAuthenticatedIdToken,
  firebaseConfig,
  resolveAuditMediaUrl,
  signInInstitutionalGoogle,
  signInTerminalGuest,
  signOutTerminalSession,
  subscribeToAuthSession,
  type TerminalSessionState,
} from './lib/firebase';
import {
  FEEDBACK_TAGS_SEEDED,
  formatDecimalDisplay,
  formatSignedBps,
  formatSignedPct,
  formatUnitDisplay,
  type AutoPreparePlan,
  type DatasetKey,
  type DensityMode,
  type DiscrepancyCard,
} from './types/vericall';

export type HaloTheme = 'G1' | 'G2' | 'G3';

function detectInitialHaloTheme(): HaloTheme {
  if (typeof window === 'undefined') {
    return 'G1';
  }
  const params = new URLSearchParams(window.location.search);
  const raw = (params.get('halo') || params.get('v') || '').trim().toUpperCase();
  if (raw === 'G1' || raw === 'G2' || raw === 'G3') {
    return raw as HaloTheme;
  }
  if (raw === 'DARK') {
    return 'G3';
  }
  return 'G1';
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
    availableReports,
    selectExistingReport,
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
  const [deskTab, setDeskTab] = useState<EvidenceDeskTab>('filing');
  const [focusedCardId, setFocusedCardId] = useState<string | null>(null);
  const [seekRequest, setSeekRequest] = useState<AudioSeekRequest | null>(null);
  const [isTransientSeeking, setIsTransientSeeking] = useState<boolean>(false);
  const [isProofLockedPulse, setIsProofLockedPulse] = useState<boolean>(false);
  const [isHeaderScrolled, setIsHeaderScrolled] = useState<boolean>(false);
  const [previewState, setPreviewState] = useState<FriendlyStateKind | null>(
    detectInitialPreviewState,
  );
  const [activeFilingBriefQuery, setActiveFilingBriefQuery] = useState<string | null>(
    null,
  );
  const [isAutoPreparingCompany, setIsAutoPreparingCompany] = useState<string | null>(
    null,
  );
  const [grillWizardState, setGrillWizardState] = useState<{
    isOpen: boolean;
    initialQuery: string;
    preloadedPlan: AutoPreparePlan | null;
  }>({
    isOpen: false,
    initialQuery: '',
    preloadedPlan: null,
  });
  const [addCompanyRequest, setAddCompanyRequest] =
    useState<PrefilledAddCompanyRequest | null>(null);
  const [pdfJumpTarget, setPdfJumpTarget] = useState<PdfJumpTarget>({
    page: 1,
    nonce: 0,
  });

  const progressBarRef = useRef<HTMLDivElement | null>(null);
  const proofSheetRef = useRef<HTMLElement | null>(null);

  const [authSession, setAuthSession] = useState<TerminalSessionState>({
    uid: null,
    displayName: null,
    email: null,
    isAnonymous: false,
    isLocalFallbackGuest: false,
    firebaseReady: false,
  });
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    const unsub = subscribeToAuthSession((_user, state) => {
      setAuthSession(state);
    });
    if (firebaseConfig.isConfigured) {
      void ensureAuthenticatedIdToken();
    }
    return () => unsub();
  }, []);

  useEffect(() => {
    document.body.dataset.haloTheme = haloTheme;
    return () => {
      delete document.body.dataset.haloTheme;
    };
  }, [haloTheme]);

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

  // Sync first contradiction & filing page when switching company reports
  useEffect(() => {
    const firstCard = effectiveReport.discrepancy_cards?.[0] ?? null;
    if (firstCard) {
      setFocusedCardId(firstCard.card_id);
      setDeskTab('filing');
      setPdfJumpTarget({
        page: firstCard.filing_reality.page_number || 1,
        citationLabel: `${firstCard.filing_reality.statement_or_table} · Page ${firstCard.filing_reality.page_number}`,
        nonce: Date.now(),
      });
    } else {
      setFocusedCardId(null);
      setPdfJumpTarget({ page: 1, nonce: Date.now() });
    }
  }, [effectiveReport.audit_id, previewState]);

  const pulseTransientLoader = useCallback(() => {
    setIsTransientSeeking(true);
    setIsProofLockedPulse(false);
    window.requestAnimationFrame(() => setIsProofLockedPulse(true));
    window.setTimeout(() => setIsTransientSeeking(false), 260);
    window.setTimeout(() => setIsProofLockedPulse(false), 620);
  }, []);

  const scrollToProofSheet = useCallback(() => {
    const el = proofSheetRef.current;
    if (!el || typeof window === 'undefined') return;
    const rect = el.getBoundingClientRect();
    const targetTop = Math.max(0, window.scrollY + rect.top - 72);
    window.scrollTo({ top: targetTop, behavior: 'smooth' });
  }, []);

  const ensureProofSheetVisible = useCallback(() => {
    const el = proofSheetRef.current;
    if (!el || typeof window === 'undefined') return;
    const rect = el.getBoundingClientRect();
    if (rect.top > window.innerHeight * 0.48 || rect.top < 56) {
      scrollToProofSheet();
    }
  }, [scrollToProofSheet]);

  const sortedCards = useMemo(() => {
    const rank: Record<string, number> = { CRITICAL: 0, HIGH: 1, MEDIUM: 2 };
    const raw = [...(effectiveReport.discrepancy_cards || [])];
    raw.sort((a, b) => (rank[a.severity] ?? 9) - (rank[b.severity] ?? 9));
    return raw;
  }, [effectiveReport.discrepancy_cards]);

  const { activeCard, activeCardIndex } = useMemo(() => {
    const idx = sortedCards.findIndex((c) => c.card_id === focusedCardId);
    if (idx >= 0) {
      return { activeCard: sortedCards[idx], activeCardIndex: idx };
    }
    return { activeCard: sortedCards[0] ?? null, activeCardIndex: 0 };
  }, [focusedCardId, sortedCards]);

  const handleSelectCardEvidence = useCallback(
    (card: DiscrepancyCard, targetTab?: EvidenceDeskTab, scrollToProof = false) => {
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
      if (scrollToProof) {
        scrollToProofSheet();
      }
    },
    [pulseTransientLoader, scrollToProofSheet],
  );

  const handlePlayAudioAtSec = useCallback(
    (
      seconds: number,
      cardId?: string,
      options?: { autoplay?: boolean; scrollToProof?: boolean },
    ) => {
      if (cardId) {
        setFocusedCardId(cardId);
      }
      pulseTransientLoader();
      setSeekRequest({
        seconds,
        cardId,
        autoplay: options?.autoplay ?? true,
        nonce: Date.now(),
      });
      if (options?.scrollToProof) {
        scrollToProofSheet();
      }
    },
    [pulseTransientLoader, scrollToProofSheet],
  );

  const handleJumpPdfPage = useCallback(
    (page: number, citationLabel?: string, cardId?: string) => {
      if (cardId) {
        setFocusedCardId(cardId);
      }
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
      pulseTransientLoader();
      if (tab === 'pdf' || tab === 'filing') {
        setPdfJumpTarget({
          page: card.filing_reality.page_number,
          citationLabel: `${card.filing_reality.statement_or_table} · Page ${card.filing_reality.page_number}`,
          nonce: Date.now(),
        });
      }
      scrollToProofSheet();
    },
    [pulseTransientLoader, scrollToProofSheet],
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
      isLocalFallbackGuest: false,
    }));
  }, []);

  const resetToHomeSummary = useCallback(() => {
    setPreviewState(null);
    setActiveFilingBriefQuery(null);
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

  const scrollToAuditReportAnchor = useCallback(() => {
    if (typeof window === 'undefined') return;
    window.requestAnimationFrame(() => {
      const anchor = document.getElementById('audit-report-anchor');
      if (!anchor) return;
      const rect = anchor.getBoundingClientRect();
      const targetTop = Math.max(0, window.scrollY + rect.top - 68);
      window.scrollTo({ top: targetTop, behavior: 'smooth' });
    });
  }, []);

  const handleInspectCompanyFiling = useCallback(
    (queryOrTicker: string) => {
      const cleaned = queryOrTicker.trim();
      if (!cleaned) return;
      setPreviewState(null);
      pulseTransientLoader();
      setActiveFilingBriefQuery(cleaned);
      if (typeof window !== 'undefined') {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      }
    },
    [pulseTransientLoader],
  );

  const handleOpenAuditedDataset = useCallback(
    (ds: DatasetKey, auditId?: string | null) => {
      setPreviewState(null);
      setActiveFilingBriefQuery(null);
      pulseTransientLoader();
      if (auditId) {
        const matched = availableReports.find((r) => r.audit_id === auditId);
        if (matched) {
          selectExistingReport(matched);
        } else {
          selectDataset(ds);
        }
      } else {
        selectDataset(ds);
      }
      scrollToAuditReportAnchor();
    },
    [
      availableReports,
      pulseTransientLoader,
      scrollToAuditReportAnchor,
      selectDataset,
      selectExistingReport,
    ],
  );

  const handleAutoAnalyzeCompany = useCallback(
    async (queryOrTicker: string) => {
      const cleaned = queryOrTicker.trim();
      if (!cleaned) return;
      setPreviewState(null);
      clearPipelineError();
      setIsAutoPreparingCompany(
        `Auto-downloading ${cleaned.toUpperCase()} PDF + Call Audio & starting analysis…`,
      );

      try {
        const plan = await fetchAutoPreparePlan(cleaned);

        if (
          plan.ready_for_zero_touch &&
          !plan.needs_user_input &&
          plan.pdf_download_url &&
          plan.audio_download_url
        ) {
          const pdfFilename =
            plan.pdf_filename || `${plan.ticker}_Statutory_Filing.pdf`;
          const audioFilename =
            plan.audio_filename || `${plan.ticker}_Earnings_Call_Clip.wav`;
          const lowerAudio = audioFilename.toLowerCase();
          const audioMime = lowerAudio.endsWith('.wav')
            ? 'audio/wav'
            : lowerAudio.endsWith('.m4a')
              ? 'audio/mp4'
              : 'audio/mpeg';

          setIsAutoPreparingCompany(
            `Auto-downloading ${plan.ticker} PDF + Call Audio & starting analysis…`,
          );

          const [pdfFile, audioFile] = await Promise.all([
            fetchFilingBlobAsFile(
              plan.pdf_download_url,
              pdfFilename,
              'application/pdf',
            ),
            fetchFilingBlobAsFile(
              plan.audio_download_url,
              audioFilename,
              audioMime,
            ),
          ]);

          triggerBrowserFileDownload(pdfFile, pdfFile.name);
          triggerBrowserFileDownload(audioFile, audioFile.name);

          setIsAutoPreparingCompany(null);
          setActiveFilingBriefQuery(null);
          scrollToAuditReportAnchor();
          if (typeof window !== 'undefined') {
            window.setTimeout(() => scrollToAuditReportAnchor(), 75);
          }

          await runLiveAudit({
            datasetKey: plan.dataset_key,
            mode: plan.recommended_mode,
            companyName: plan.company_name,
            ticker: plan.ticker,
            fiscalPeriod: plan.fiscal_period,
            pdfFile,
            audioFile,
            useLiveSecFeed: false,
          });
          return;
        }

        setIsAutoPreparingCompany(null);
        setGrillWizardState({
          isOpen: true,
          initialQuery: cleaned,
          preloadedPlan: plan,
        });
      } catch {
        setIsAutoPreparingCompany(null);
        setGrillWizardState({
          isOpen: true,
          initialQuery: cleaned,
          preloadedPlan: null,
        });
      }
    },
    [clearPipelineError, runLiveAudit, scrollToAuditReportAnchor],
  );

  const driftCount = activeCard?.historical_drift?.length ?? 0;
  const totalReportDriftCount = useMemo(
    () =>
      (effectiveReport.discrepancy_cards || []).reduce(
        (acc, c) => acc + (c.historical_drift?.length || 0),
        0,
      ),
    [effectiveReport.discrepancy_cards],
  );
  const displayedDriftBadge = driftCount > 0 ? driftCount : totalReportDriftCount;
  const isKineticActive =
    isRunningAudit ||
    isLoadingInitial ||
    isTransientSeeking ||
    Boolean(isAutoPreparingCompany);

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

  return (
    <div
      className="theme-paper editorial-shell"
      data-density={density}
      data-halo-theme={haloTheme}
      data-testid="editorial-sheet-root"
    >
      {/* Porcelain / Nebula Base Tint + Crisp Full-Viewport Grid + Bright Antigravity × Gemini Aurora */}
      <div className="ev2-canvas-tint" aria-hidden="true" />
      <div className="ev2-bg-grid-layer" aria-hidden="true" />
      <div className="ev2-backdrop" aria-hidden="true">
        <div className="ev2-bg-orbs" />
        <svg
          className="ev2-ag-orbit"
          viewBox="0 0 1440 440"
          fill="none"
          preserveAspectRatio="none"
        >
          <defs>
            <linearGradient id="ev2-orbit-grad" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#2563eb" stopOpacity="0.1" />
              <stop offset="24%" stopColor="#4285f4" stopOpacity="0.65" />
              <stop offset="50%" stopColor="#9b72cb" stopOpacity="0.72" />
              <stop offset="76%" stopColor="#06b6d4" stopOpacity="0.65" />
              <stop offset="100%" stopColor="#38bdf8" stopOpacity="0.1" />
            </linearGradient>
            <filter id="ev2-horizon-glow" x="-10%" y="-20%" width="120%" height="140%">
              <feGaussianBlur stdDeviation="3.5" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>
          <ellipse
            cx="720"
            cy="-45"
            rx="780"
            ry="290"
            stroke="url(#ev2-orbit-grad)"
            strokeWidth="2"
            filter="url(#ev2-horizon-glow)"
          />
          <ellipse
            cx="720"
            cy="-80"
            rx="560"
            ry="245"
            stroke="#4285f4"
            strokeOpacity="0.45"
            strokeWidth="1.5"
            strokeDasharray="6 8"
          />
          <circle className="ev2-mote m1" cx="195" cy="182" r="3.4" fill="#2563eb" filter="url(#ev2-horizon-glow)" />
          <circle className="ev2-mote m2" cx="465" cy="136" r="3.1" fill="#9b72cb" filter="url(#ev2-horizon-glow)" />
          <circle className="ev2-mote m3" cx="720" cy="198" r="2.5" fill="#ec4899" />
          <circle className="ev2-mote m3" cx="955" cy="164" r="3.5" fill="#06b6d4" filter="url(#ev2-horizon-glow)" />
          <circle className="ev2-mote m1" cx="1235" cy="144" r="3" fill="#ec4899" filter="url(#ev2-horizon-glow)" />
        </svg>
      </div>

      {/* Top Kinetic Activity Line & Scroll Progress */}
      <div
        className={`e2-kinetic-loader ${isKineticActive ? 'is-active' : ''}`}
        aria-hidden="true"
      />
      <div className="e2-scroll-progress" aria-hidden="true">
        <div className="e2-scroll-progress-bar" ref={progressBarRef} />
      </div>

      {/* Option E v2 56px Top Command Header */}
      <InstitutionalHeader
        report={effectiveReport}
        selectedDataset={selectedDataset}
        onSelectDataset={(ds) => {
          setPreviewState(null);
          setActiveFilingBriefQuery(null);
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
        onRunAudit={async (params) => {
          setActiveFilingBriefQuery(null);
          return runLiveAudit(params);
        }}
        onOpenCopilot={() => setIsCopilotOpen(true)}
        onTogglePipelineDrawer={() => setIsPipelineDrawerOpen((prev) => !prev)}
        isPipelineDrawerOpen={isPipelineDrawerOpen}
        authSession={authSession}
        onSignInGuest={handleSignInGuest}
        onSignInGoogle={handleSignInGoogle}
        onSignOut={handleSignOut}
        previewState={previewState}
        addCompanyRequest={addCompanyRequest}
      />

      {/* Collapsible 7-Step Trail Banner */}
      <PipelineGraphStepper
        events={report.pipeline_events || []}
        criticPassesCompleted={report.critic_passes_completed || 1}
        isRunning={isRunningAudit}
        isOpenWhenIdle={isPipelineDrawerOpen}
        onClose={() => setIsPipelineDrawerOpen(false)}
      />

      {/* Friendly Inline Banner (Wi-Fi Hiccup / Mic Shy / Error) */}
      {inlineFriendlyBanner && !fullScreenFriendlyError && (
        <FriendlyAnimojiState
          compactBanner
          info={inlineFriendlyBanner}
          primaryActionLabel="Got It"
          onPrimaryAction={resetToHomeSummary}
        />
      )}

      {/* Full-Screen Friendly Memoji Error State OR Option E v2 Centered 1280px Studio Flow */}
      {fullScreenFriendlyError ? (
        <FriendlyAnimojiState
          info={fullScreenFriendlyError}
          primaryActionLabel="Take Me Back Home"
          onPrimaryAction={resetToHomeSummary}
          secondaryActionLabel="Open Another Company Call"
          onSecondaryAction={() => {
            resetToHomeSummary();
            selectDataset(selectedDataset === 'US_10Q' ? 'SEBI_LODR' : 'US_10Q');
          }}
        />
      ) : (
        <main className="ev2-main">
          {/* 0. First-Glance Company Search & Add Omnibar */}
          <CompanySearchOmnibar
            activeReportId={effectiveReport.audit_id}
            availableReports={availableReports}
            onSelectExistingReport={(rep) => {
              setPreviewState(null);
              setActiveFilingBriefQuery(null);
              pulseTransientLoader();
              selectExistingReport(rep);
              scrollToAuditReportAnchor();
            }}
            onInspectCompanyFiling={handleInspectCompanyFiling}
            onAutoAnalyzeCompany={(q) => void handleAutoAnalyzeCompany(q)}
            onOpenAddCompanyModal={(prefill) =>
              setAddCompanyRequest({
                nonce: Date.now(),
                companyName: prefill?.companyName,
                ticker: prefill?.ticker,
                datasetKey: prefill?.datasetKey,
                fiscalPeriod: prefill?.fiscalPeriod,
                pdfFile: prefill?.pdfFile,
                audioFile: prefill?.audioFile,
                source: prefill?.source,
              })
            }
          />

          {isAutoPreparingCompany && (
            <div
              className="ev2-auto-prepare-pill"
              role="status"
              aria-live="polite"
              data-testid="auto-prepare-progress-pill"
            >
              <div className="ev2-auto-prepare-pill-left">
                <span className="e2-spinner" aria-hidden="true" />
                <span>{isAutoPreparingCompany}</span>
              </div>
              <span
                className="tabular-mono"
                style={{ fontSize: '11.5px', color: 'var(--ink-muted)' }}
              >
                PDF + Audio Auto-Fetch
              </span>
            </div>
          )}

          {activeFilingBriefQuery ? (
            <CompanyFilingBriefView
              queryOrTicker={activeFilingBriefQuery}
              onBackToFeed={() => setActiveFilingBriefQuery(null)}
              onOpenCompletedAudit={handleOpenAuditedDataset}
              onAutoAnalyzeCompany={(q) => void handleAutoAnalyzeCompany(q)}
              isAutoAnalyzing={Boolean(isAutoPreparingCompany)}
              onStartAuditWithFiling={(prefill) =>
                setAddCompanyRequest({
                  nonce: Date.now(),
                  companyName: prefill.companyName,
                  ticker: prefill.ticker,
                  datasetKey: prefill.datasetKey,
                  fiscalPeriod: prefill.fiscalPeriod,
                  source: prefill.source,
                })
              }
            />
          ) : (
            <>
              {/* 0.5 Prominent Above-the-Fold Live IPO / Quarterly / Annual Filings & News Feed */}
              <LiveFilingsFeedLanding
                activeDataset={selectedDataset}
                onInspectCompanyFiling={handleInspectCompanyFiling}
                onOpenAuditedDataset={(ds) => handleOpenAuditedDataset(ds)}
                onAutoAnalyzeCompany={(q) => void handleAutoAnalyzeCompany(q)}
              />

              {/* Anchor & Section Divider for Full Call-vs-Filing Audit Reports */}
              <div id="audit-report-anchor" className="ev2-audit-anchor-wrap">
                <div className="ev2-audit-divider-bar">
                  <div className="ev2-audit-divider-left">
                    <span className="ev2-audit-divider-kicker">
                      Featured Call-vs-Filing Audit Reports
                    </span>
                    <span className="ev2-audit-divider-sub">
                      Spoken executive claims cross-checked against statutory filings
                    </span>
                  </div>

                  <div
                    className="ev2-audit-switcher"
                    role="group"
                    aria-label="Featured audited company switcher"
                  >
                    {(
                      [
                        { key: 'US_10Q' as DatasetKey, label: 'HP Inc.', ticker: 'HPQ' },
                        { key: 'SEBI_LODR' as DatasetKey, label: 'Infosys', ticker: 'INFY' },
                        { key: 'IPO_DRHP' as DatasetKey, label: 'Fractal', ticker: 'FRAC' },
                      ] as const
                    ).map((item) => {
                      const isSelected = selectedDataset === item.key && !previewState;
                      return (
                        <button
                          key={item.key}
                          type="button"
                          className={`ev2-audit-switch-pill ${
                            isSelected ? 'is-active' : ''
                          }`}
                          onClick={() => {
                            setPreviewState(null);
                            pulseTransientLoader();
                            selectDataset(item.key);
                          }}
                        >
                          <span>{item.label}</span>
                          <span className="tabular-mono ev2-audit-switch-ticker">
                            {item.ticker}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* 1. Full-Width Frosted Hero Scorecard */}
                <ExecutiveCredibilityDial report={effectiveReport} />

                {/* 2. 2×2 Compact Finding Cards Grid */}
                <DiscrepancyCardList
                  report={effectiveReport}
                  density={density}
                  onChangeDensity={setDensity}
                  focusedCardId={focusedCardId}
                  onSelectCardEvidence={handleSelectCardEvidence}
                  onPlayAudioAtSec={handlePlayAudioAtSec}
                  onJumpPdfPage={(page, label, cardId) => {
                    handleJumpPdfPage(page, label, cardId);
                    setDeskTab('pdf');
                    scrollToProofSheet();
                  }}
                  onOpenEvidenceTab={handleOpenEvidenceTab}
                  onScrollToProofSheet={scrollToProofSheet}
                  onResetCleanPreview={
                    previewState === 'CLEAN_REPORT' ? resetToHomeSummary : undefined
                  }
                />

                {/* 3. Full-Width Side-by-Side Proof Sheet Below 2×2 Grid */}
                {activeCard && (
                  <section
                    ref={proofSheetRef}
                    className={`ev2-evidence-sheet evidence-desk-pane ${
                      isProofLockedPulse ? 'is-locked-pulse' : ''
                    }`}
                    aria-label="Side-by-Side Proof"
                  >
              <div className="ev2-sheet-head desk-top-header">
                <div>
                  <div className="ev2-sheet-kicker">
                    Side-by-Side Proof · Official Report Page{' '}
                    {activeCard.filing_reality.page_number}
                  </div>
                  <h2 className="ev2-sheet-title">
                    {activeCard.filing_reality.statement_or_table}
                  </h2>
                </div>

                <div className="ev2-seg-group" role="tablist" aria-label="Evidence Views">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={deskTab === 'filing'}
                    data-testid="desk-tab-filing"
                    className={`ev2-seg-btn ${deskTab === 'filing' ? 'is-active' : ''}`}
                    onClick={() => {
                      setDeskTab('filing');
                      ensureProofSheetVisible();
                    }}
                  >
                    Numbers in Report
                  </button>

                  <button
                    type="button"
                    role="tab"
                    aria-selected={deskTab === 'pdf'}
                    data-testid="desk-tab-pdf"
                    className={`ev2-seg-btn ${deskTab === 'pdf' ? 'is-active' : ''}`}
                    onClick={() => {
                      setDeskTab('pdf');
                      ensureProofSheetVisible();
                    }}
                  >
                    Official Filing PDF (Page {pdfJumpTarget.page})
                  </button>

                  <button
                    type="button"
                    role="tab"
                    aria-selected={deskTab === 'history'}
                    data-testid="desk-tab-history"
                    className={`ev2-seg-btn ${deskTab === 'history' ? 'is-active' : ''}`}
                    onClick={() => {
                      setDeskTab('history');
                      ensureProofSheetVisible();
                    }}
                  >
                    What They Said Past Quarters
                    {displayedDriftBadge > 0 ? ` (${displayedDriftBadge})` : ''}
                  </button>

                  <button
                    type="button"
                    role="tab"
                    aria-selected={deskTab === 'proof'}
                    data-testid="desk-tab-proof"
                    className={`ev2-seg-btn ${deskTab === 'proof' ? 'is-active' : ''}`}
                    onClick={() => {
                      setDeskTab('proof');
                      ensureProofSheetVisible();
                    }}
                  >
                    Math Double-Check
                  </button>
                </div>
              </div>

              {/* Always-mounted Citation & Page Jump Strip (keeps #page=N synced) */}
              <PdfDeepViewer
                report={effectiveReport}
                jumpTarget={pdfJumpTarget}
                onManualPageChange={(nextPage) => handleJumpPdfPage(nextPage)}
                showFrame={false}
                onRequestOpenPdfTab={() => setDeskTab('pdf')}
              />

              <div className="ev2-sheet-body">
                <div className="ev2-evidence-split">
                  {/* Left: Verbatim Spoken Quote + Plain-English Explanation + Clarity Tags */}
                  <div>
                    <div className="ev2-quote-box">
                      <div
                        style={{
                          fontSize: '11.5px',
                          color: 'var(--ink-muted)',
                          marginBottom: '6px',
                          fontWeight: 600,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: '8px',
                        }}
                      >
                        <span>
                          What {activeCard.audio_claim.speaker_role} said at{' '}
                          {activeCard.audio_claim.timestamp_mm_ss}:
                        </span>
                        <button
                          type="button"
                          className="ev2-time-pill tabular-mono"
                          onClick={() =>
                            handlePlayAudioAtSec(
                              activeCard.audio_claim.audio_timestamp_sec,
                              activeCard.card_id,
                              { autoplay: true },
                            )
                          }
                        >
                          <Play size={10} />
                          Hear Clip ({activeCard.audio_claim.timestamp_mm_ss})
                        </button>
                      </div>
                      <blockquote className="ev2-quote-text">
                        &ldquo;{activeCard.audio_claim.verbatim_quote}&rdquo;
                      </blockquote>
                    </div>

                    <p className="ev2-analysis-text">{activeCard.forensic_analysis}</p>

                    <div className="ev2-feedback-row">
                      <span style={{ fontSize: '11px', color: 'var(--ink-muted)', marginRight: '2px' }}>
                        Was this clear?
                      </span>
                      {FEEDBACK_TAGS_SEEDED.map((tag) => {
                        const count = effectiveReport.feedback_counts?.[tag] ?? 0;
                        const voteKey = `${effectiveReport.audit_id}:${activeCard.card_id}:${tag}`;
                        const hasVoted = Boolean(votedKeys[voteKey]);
                        const tagSlug = tag.toLowerCase().replace(/\s+/g, '-');

                        return (
                          <button
                            key={tag}
                            type="button"
                            data-testid={`feedback-tag-${activeCardIndex}-${tagSlug}`}
                            className={`feedback-tag-btn ${hasVoted ? 'is-voted' : ''}`}
                            onClick={() => submitFeedbackTag(tag, activeCard.card_id)}
                          >
                            <ThumbsUp size={10} />
                            <span>{tag}</span>
                            {count > 0 && (
                              <span className="tabular-mono" style={{ fontWeight: 600 }}>
                                {count}
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Right: Segmented Tab Content (Numbers in Report / PDF / Drift / Math Proof) */}
                  <div
                    key={`${activeCard.card_id}-${deskTab}`}
                    className="desk-tab-panel ev2-tab-glide"
                  >
                    {deskTab === 'filing' && (
                      <div>
                        <table className="ev2-table statutory-table">
                          <thead>
                            <tr>
                              <th>Line in Official Report</th>
                              <th>This Period ({effectiveReport.fiscal_period})</th>
                              <th>Last Period ({activeCard.filing_reality.comparison_basis})</th>
                              <th>Real Change</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr>
                              <td style={{ fontWeight: 500 }}>
                                Claimed on Call ({activeCard.audio_claim.speaker_role})
                              </td>
                              <td className="tabular-mono num">
                                {activeCard.audio_claim.claimed_value_raw}
                              </td>
                              <td className="tabular-mono num" style={{ color: 'var(--ink-muted)' }}>
                                {activeCard.audio_claim.comparison_basis}
                              </td>
                              <td className="tabular-mono num" style={{ color: 'var(--accent-claim)', fontWeight: 600 }}>
                                Spoken Claim
                              </td>
                            </tr>
                            <tr className="is-highlight-row">
                              <td style={{ fontWeight: 600 }}>
                                {activeCard.filing_reality.metric_name} (
                                {formatUnitDisplay(activeCard.filing_reality.unit)})
                              </td>
                              <td className="tabular-mono num">
                                {formatDecimalDisplay(activeCard.filing_reality.current_period_value)}
                              </td>
                              <td className="tabular-mono num" style={{ color: 'var(--ink-muted)' }}>
                                {formatDecimalDisplay(activeCard.filing_reality.prior_period_value)}
                              </td>
                              <td
                                className="tabular-mono num"
                                style={{ fontWeight: 700, color: 'var(--sev-critical-text)' }}
                              >
                                {formatSignedBps(activeCard.verified_math.computed_bps_delta)} (
                                {formatSignedPct(activeCard.verified_math.computed_pct_delta)})
                              </td>
                            </tr>
                          </tbody>
                        </table>

                        {(activeCard.filing_reality.footnote_ref ||
                          activeCard.filing_reality.footnote_disclosure_risk) && (
                          <div className="ev2-footnote">
                            {activeCard.filing_reality.footnote_ref && (
                              <strong style={{ color: 'var(--ink-primary)' }}>
                                {activeCard.filing_reality.footnote_ref}:{' '}
                              </strong>
                            )}
                            {activeCard.filing_reality.footnote_disclosure_risk}
                          </div>
                        )}
                      </div>
                    )}

                    {deskTab === 'pdf' && (() => {
                      const resolvedPdfBase = resolveAuditMediaUrl(
                        effectiveReport.audit_id,
                        effectiveReport.pdf_url,
                        'pdf',
                      ).split('#')[0];
                      const pdfUrlWithPage = `${resolvedPdfBase}#page=${pdfJumpTarget.page}&view=FitH&navpanes=0`;
                      return (
                        <div className="pdf-frame-wrapper">
                          <object
                            key={`${effectiveReport.audit_id}-p${pdfJumpTarget.page}-n${pdfJumpTarget.nonce}`}
                            data={pdfUrlWithPage}
                            type="application/pdf"
                            className="pdf-iframe"
                            aria-label={`Official Filing PDF ${effectiveReport.company_name} page ${pdfJumpTarget.page}`}
                          >
                            <iframe
                              title={`Official Filing PDF — ${effectiveReport.company_name} (Page ${pdfJumpTarget.page})`}
                              src={pdfUrlWithPage}
                              className="pdf-iframe"
                            />
                          </object>
                        </div>
                      );
                    })()}

                    {deskTab === 'history' && (
                      <HistoricalDriftTimeline
                        matches={activeCard.historical_drift}
                        currentPeriodLabel={effectiveReport.fiscal_period}
                        currentClaimSummary={`${activeCard.audio_claim.speaker_role} claimed "${activeCard.audio_claim.claimed_value_raw}", whereas the filing reports ${formatDecimalDisplay(
                          activeCard.filing_reality.current_period_value,
                        )} (${formatUnitDisplay(activeCard.filing_reality.unit)}).`}
                        allCards={sortedCards}
                        onSelectCard={(card) => handleSelectCardEvidence(card, 'history', false)}
                      />
                    )}

                    {deskTab === 'proof' && (
                      <SandboxProofInspector
                        verifiedMath={activeCard.verified_math}
                        report={effectiveReport}
                        testIdPrefix="desk-proof-toggle-"
                      />
                    )}
                  </div>
                </div>
              </div>
            </section>
          )}
              </div>

              <footer className="ev2-scroll-end-seal">
                <span>
                  MarginCall · Every number double-checked directly against the official company report
                </span>
                {activeCard?.verified_math?.sha256_proof_hash && (
                  <span className="tabular-mono">
                    Verified Receipt #{activeCard.verified_math.sha256_proof_hash.slice(0, 10).toUpperCase()}
                  </span>
                )}
              </footer>
            </>
          )}
        </main>
      )}

      <div className="ev2-bottom-fade" aria-hidden="true" />

      {/* 4. Floating Centered Bottom Machined Audio Transport Console */}
      <WaveformAcousticPane
        report={effectiveReport}
        seekRequest={seekRequest}
        focusedCardId={focusedCardId}
        onSelectCard={(card) => handleSelectCardEvidence(card)}
        onOpenCopilot={() => setIsCopilotOpen(true)}
        isDark={haloTheme === 'G3'}
      />

      {/* Grill-Me One-Question-at-a-Time Intake Wizard */}
      <GrillMeIntakeWizard
        isOpen={grillWizardState.isOpen}
        initialQuery={grillWizardState.initialQuery}
        preloadedPlan={grillWizardState.preloadedPlan}
        onClose={() =>
          setGrillWizardState((prev) => ({ ...prev, isOpen: false }))
        }
        onCompleteAndAnalyze={async (payload) => {
          setGrillWizardState((prev) => ({ ...prev, isOpen: false }));
          setActiveFilingBriefQuery(null);
          scrollToAuditReportAnchor();
          if (typeof window !== 'undefined') {
            window.setTimeout(() => scrollToAuditReportAnchor(), 75);
          }
          await runLiveAudit(payload);
        }}
      />

      {/* Slide-Over Voice & Text Assistant Drawer */}
      <LiveVoiceCopilotDrawer
        isOpen={isCopilotOpen}
        onClose={() => setIsCopilotOpen(false)}
        report={effectiveReport}
        onJumpPdfPage={(page, label) => {
          handleJumpPdfPage(page, label);
          setDeskTab('pdf');
        }}
        onSeekAudioSec={(sec) => handlePlayAudioAtSec(sec)}
      />
    </div>
  );
};

export default App;
