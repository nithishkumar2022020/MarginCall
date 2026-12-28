import React, { useCallback, useEffect, useState } from 'react';
import { DiscrepancyCardList } from './components/DiscrepancyCardList';
import { ExecutiveCredibilityDial } from './components/ExecutiveCredibilityDial';
import { InstitutionalHeader } from './components/InstitutionalHeader';
import { LiveVoiceCopilotDrawer } from './components/LiveVoiceCopilotDrawer';
import { PdfDeepViewer, type PdfJumpTarget } from './components/PdfDeepViewer';
import { PipelineGraphStepper } from './components/PipelineGraphStepper';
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
import type { DensityMode, DiscrepancyCard } from './types/vericall';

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

  // Sync default focused card & initial PDF page whenever the active AuditReport changes
  useEffect(() => {
    const firstCard = report.discrepancy_cards?.[0] ?? null;
    if (firstCard) {
      setFocusedCardId(firstCard.card_id);
      setPdfJumpTarget({
        page: firstCard.filing_reality.page_number || 1,
        citationLabel: `${firstCard.filing_reality.statement_or_table} · p. ${firstCard.filing_reality.page_number}`,
        nonce: Date.now(),
      });
    } else {
      setFocusedCardId(null);
      setPdfJumpTarget({ page: 1, nonce: Date.now() });
    }
  }, [report.audit_id]);

  const handleSelectCardEvidence = useCallback((card: DiscrepancyCard) => {
    setFocusedCardId(card.card_id);
    setSeekRequest({
      seconds: card.audio_claim.audio_timestamp_sec,
      cardId: card.card_id,
      autoplay: false,
      nonce: Date.now(),
    });
    setPdfJumpTarget({
      page: card.filing_reality.page_number,
      citationLabel: `${card.filing_reality.statement_or_table} · p. ${card.filing_reality.page_number}`,
      nonce: Date.now(),
    });
  }, []);

  const handleSeekAudioSec = useCallback((seconds: number, cardId?: string) => {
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
      setPdfJumpTarget({
        page: Math.max(1, page),
        citationLabel,
        nonce: Date.now(),
      });
    },
    [],
  );

  const handleSignInGuest = useCallback(async () => {
    setAuthError(null);
    try {
      const next = await signInTerminalGuest();
      setAuthSession(next);
    } catch (err) {
      setAuthError((err as Error).message || 'Anonymous terminal sign-in failed.');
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

  return (
    <div
      className="theme-paper editorial-shell"
      data-density={density}
      data-testid="editorial-sheet-root"
    >
      {/* Institutional Masthead & Dataset/Density/Copilot/Auth Bar */}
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
        authSession={authSession}
        onSignInGuest={handleSignInGuest}
        onSignInGoogle={handleSignInGoogle}
        onSignOut={handleSignOut}
        authError={authError}
      />

      {/* Horizontal ADK 2.x Pipeline DAG Stepper */}
      <PipelineGraphStepper
        events={report.pipeline_events || []}
        criticPassesCompleted={report.critic_passes_completed || 1}
        isRunning={isRunningAudit}
      />

      {pipelineError && (
        <div
          role="alert"
          style={{
            maxWidth: '1680px',
            width: '100%',
            margin: '0.75rem auto 0',
            padding: '0.55rem var(--sheet-px)',
          }}
        >
          <div
            style={{
              backgroundColor: 'var(--sev-critical-bg)',
              border: '1px solid var(--sev-critical-border)',
              color: 'var(--sev-critical-text)',
              borderRadius: '4px',
              padding: '0.55rem 0.85rem',
              fontSize: '0.78rem',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '0.75rem',
            }}
          >
            <span>{pipelineError}</span>
            <button
              type="button"
              className="btn-editorial"
              onClick={clearPipelineError}
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {/* Split-Screen Synchronized Editorial Workspace */}
      <main className="editorial-workspace">
        {/* Left / Top Pane: Synchronized Evidence Surface (Waveform + Statutory PDF) */}
        <div className="evidence-column">
          <WaveformAcousticPane
            report={report}
            seekRequest={seekRequest}
            focusedCardId={focusedCardId}
            onSelectCard={handleSelectCardEvidence}
          />

          <PdfDeepViewer
            report={report}
            jumpTarget={pdfJumpTarget}
            onManualPageChange={(nextPage) => handleJumpPdfPage(nextPage)}
          />
        </div>

        {/* Right / Bottom Pane: Forensic Audit Ledger (Scorecard + Discrepancy Cards + Proofs) */}
        <div className="ledger-column">
          <ExecutiveCredibilityDial report={report} />

          <DiscrepancyCardList
            report={report}
            focusedCardId={focusedCardId}
            onSelectCardEvidence={handleSelectCardEvidence}
            onSeekAudioSec={(sec, cardId) => handleSeekAudioSec(sec, cardId)}
            onJumpPdfPage={(page, label, cardId) =>
              handleJumpPdfPage(page, label, cardId)
            }
            onSubmitFeedbackTag={submitFeedbackTag}
            votedKeys={votedKeys}
          />
        </div>
      </main>

      {/* Slide-Over Gemini 3.8 Live Voice & Text Cross-Examination Drawer */}
      <LiveVoiceCopilotDrawer
        isOpen={isCopilotOpen}
        onClose={() => setIsCopilotOpen(false)}
        report={report}
        onJumpPdfPage={(page, label) => handleJumpPdfPage(page, label)}
        onSeekAudioSec={(sec) => handleSeekAudioSec(sec)}
      />
    </div>
  );
};

export default App;
