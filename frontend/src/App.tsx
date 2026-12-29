import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  DiscrepancyCardList,
  type EvidenceDeskTab,
} from './components/DiscrepancyCardList';
import { ExecutiveCredibilityDial } from './components/ExecutiveCredibilityDial';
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

export const App: React.FC = () => {
  const {
    selectedDataset,
    selectDataset,
    report,
    sourceMode,
    isRunningAudit,
    pipelineError,
    clearPipelineError,
    runLiveAudit,
    submitFeedbackTag,
    votedKeys,
  } = useAuditPipeline();

  const [density, setDensity] = useState<DensityMode>('comfortable');
  const [isCopilotOpen, setIsCopilotOpen] = useState<boolean>(false);
  const [isPipelineDrawerOpen, setIsPipelineDrawerOpen] = useState<boolean>(false);
  const [deskTab, setDeskTab] = useState<EvidenceDeskTab>('pdf');
  const [focusedCardId, setFocusedCardId] = useState<string | null>(null);
  const [seekRequest, setSeekRequest] = useState<AudioSeekRequest | null>(null);
  const [pdfJumpTarget, setPdfJumpTarget] = useState<PdfJumpTarget>({
    page: 1,
    nonce: 0,
  });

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
    [],
  );

  const handlePlayAudioAtSec = useCallback((seconds: number, cardId?: string) => {
    if (cardId) {
      setFocusedCardId(cardId);
    }
    setSeekRequest({
      seconds,
      cardId,
      autoplay: false,
      nonce: Date.now(),
    });
  }, []);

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

  const driftCount = activeCard?.historical_drift?.length ?? 0;

  return (
    <div
      className="theme-paper editorial-shell"
      data-density={density}
      data-testid="editorial-sheet-root"
    >
      {/* Authentic Editorial Masthead */}
      <InstitutionalHeader
        report={report}
        selectedDataset={selectedDataset}
        onSelectDataset={selectDataset}
        density={density}
        onChangeDensity={setDensity}
        sourceMode={sourceMode}
        isRunningAudit={isRunningAudit}
        onRunAudit={runLiveAudit}
        onOpenCopilot={() => setIsCopilotOpen(true)}
        onTogglePipelineDrawer={() => setIsPipelineDrawerOpen((prev) => !prev)}
        isPipelineDrawerOpen={isPipelineDrawerOpen}
        authSession={authSession}
        onSignInGuest={handleSignInGuest}
        onSignInGoogle={handleSignInGoogle}
        onSignOut={handleSignOut}
        authError={authError}
      />

      {/* Collapsible Verification Trail (Auto-Shown Only While Running or Toggled) */}
      <PipelineGraphStepper
        events={report.pipeline_events || []}
        criticPassesCompleted={report.critic_passes_completed || 1}
        isRunning={isRunningAudit}
        isOpenWhenIdle={isPipelineDrawerOpen}
        onClose={() => setIsPipelineDrawerOpen(false)}
      />

      {pipelineError && (
        <div
          role="alert"
          style={{
            padding: '0.6rem var(--gutter-x)',
            backgroundColor: 'var(--sev-critical-bg)',
            borderBottom: '1px solid var(--sev-critical-border)',
            color: 'var(--sev-critical-text)',
            fontSize: '0.8rem',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '1rem',
          }}
        >
          <span>{pipelineError}</span>
          <button type="button" className="btn-editorial" onClick={clearPipelineError}>
            Dismiss
          </button>
        </div>
      )}

      {/* Full-Width Two-Zone Workspace (Zero Negative Margin Waste) */}
      <main className="fullbleed-workspace">
        {/* LEFT ZONE: Calm Option-A Company Verdict + Numbered Findings Ledger */}
        <div className="editorial-report-pane">
          <ExecutiveCredibilityDial report={report} />

          <DiscrepancyCardList
            report={report}
            focusedCardId={focusedCardId}
            onSelectCardEvidence={handleSelectCardEvidence}
            onPlayAudioAtSec={handlePlayAudioAtSec}
            onJumpPdfPage={handleJumpPdfPage}
            onOpenEvidenceTab={handleOpenEvidenceTab}
            onSubmitFeedbackTag={submitFeedbackTag}
            votedKeys={votedKeys}
          />
        </div>

        {/* RIGHT ZONE: Sticky Full-Height Source Evidence Desk */}
        <aside className="evidence-desk-pane" aria-label="Synchronized Source Evidence">
          {/* Step 2 Signpost Header */}
          <div className="desk-top-header">
            <div className="section-step-title">
              <span className="step-badge tabular-mono">2</span>
              <span>Source Evidence — Call Recording &amp; Official Filing</span>
            </div>

            {activeCard && (
              <span
                className="tabular-mono"
                style={{ fontSize: '0.75rem', color: 'var(--ink-secondary)' }}
              >
                {activeCard.metric_name} · {activeCard.audio_claim.timestamp_mm_ss} · p.{' '}
                {activeCard.filing_reality.page_number}
              </span>
            )}
          </div>

          {/* Synchronized Call Recording Player */}
          <WaveformAcousticPane
            report={report}
            seekRequest={seekRequest}
            focusedCardId={focusedCardId}
            onSelectCard={(card) => handleSelectCardEvidence(card)}
          />

          {/* Clean Underline Evidence Tabs */}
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

          {/* Active Full-Height Evidence Tab Surface */}
          <div className="desk-tab-panel">
            {deskTab === 'pdf' && (
              <PdfDeepViewer
                report={report}
                jumpTarget={pdfJumpTarget}
                onManualPageChange={(nextPage) => handleJumpPdfPage(nextPage)}
              />
            )}

            {deskTab === 'history' && activeCard && (
              <HistoricalDriftTimeline
                matches={activeCard.historical_drift}
                currentPeriodLabel={report.fiscal_period}
                currentClaimSummary={`${activeCard.audio_claim.speaker_role} claimed "${activeCard.audio_claim.claimed_value_raw}", whereas the filing reports ${formatDecimalDisplay(
                  activeCard.filing_reality.current_period_value,
                )} (${activeCard.filing_reality.unit}).`}
              />
            )}

            {deskTab === 'proof' && activeCard && (
              <SandboxProofInspector
                verifiedMath={activeCard.verified_math}
                report={report}
                testIdPrefix="desk-proof-toggle-"
              />
            )}
          </div>
        </aside>
      </main>

      {/* Slide-Over Gemini 3.8 Live Voice & Text Assistant Drawer */}
      <LiveVoiceCopilotDrawer
        isOpen={isCopilotOpen}
        onClose={() => setIsCopilotOpen(false)}
        report={report}
        onJumpPdfPage={(page, label) => handleJumpPdfPage(page, label)}
        onSeekAudioSec={(sec) => handlePlayAudioAtSec(sec)}
      />
    </div>
  );
};

export default App;
