import React, { useEffect, useRef, useState } from 'react';
import { Mic, MicOff, RefreshCw, Send, Sparkles, Volume2, X } from 'lucide-react';
import { useLiveInterrogator } from '../hooks/useLiveInterrogator';
import type { AuditReport } from '../types/vericall';

interface LiveVoiceCopilotDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  report: AuditReport;
  onJumpPdfPage: (page: number, label?: string) => void;
  onSeekAudioSec: (seconds: number) => void;
}

const QUICK_PROMPTS_BY_DATASET: Record<string, string[]> = {
  US_10Q: [
    'Reconcile the CFO gross margin bps claim against US-GAAP page citations and Python Decimal math.',
    'Explain the Days Inventory Outstanding surge and Note 14 supplier-finance exposure.',
    'Has management repeated the "temporary one-off" logistics excuse across Q1 and Q2?',
  ],
  SEBI_LODR: [
    'Contrast the Standalone concall EBITDA claim against Reg 33 Consolidated Ind-AS figures in ₹ Crores.',
    'Summarize the related-party unbilled receivables risk disclosed in the footnotes.',
    'Where did vocal hedging peak on the earnings concall?',
  ],
  IPO_DRHP: [
    'Walk through the Restated DSO expansion vs the MD roadshow claim and cite exact DRHP pages.',
    'What contingent liabilities or promoter lease guarantees are buried in the DRHP notes?',
    'Evaluate cash conversion quality ahead of the IPO.',
  ],
};

export const LiveVoiceCopilotDrawer: React.FC<LiveVoiceCopilotDrawerProps> = ({
  isOpen,
  onClose,
  report,
  onJumpPdfPage,
  onSeekAudioSec,
}) => {
  const [promptInput, setPromptInput] = useState('');
  const feedEndRef = useRef<HTMLDivElement | null>(null);

  const {
    status,
    isRecordingVoice,
    isCopilotSpeaking,
    micLevel,
    errorMessage,
    transcripts,
    reconnect,
    startHoldToTalk,
    stopHoldToTalk,
    sendTextPrompt,
  } = useLiveInterrogator(report.audit_id, isOpen);

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [transcripts]);

  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) {
    return null;
  }

  const quickPrompts =
    QUICK_PROMPTS_BY_DATASET[report.dataset_key] ?? QUICK_PROMPTS_BY_DATASET.US_10Q;

  const handleTextSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!promptInput.trim()) {
      return;
    }
    const text = promptInput;
    setPromptInput('');
    await sendTextPrompt(text);
  };

  /**
   * Renders interactive citation chips when the copilot mentions `page N` / `p. N` or `MM:SS`.
   */
  const renderCitedTranscriptText = (text: string) => {
    const pageMatch = text.match(/\b(?:page|p\.)\s*(\d{1,3})\b/i);
    const timeMatch = text.match(/\b(\d{1,2}):(\d{2})\b/);

    return (
      <div>
        <div style={{ whiteSpace: 'pre-wrap' }}>{text}</div>
        {(pageMatch || timeMatch) && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem', marginTop: '0.45rem' }}>
            {pageMatch && (
              <button
                type="button"
                className="citation-pill"
                onClick={() =>
                  onJumpPdfPage(
                    Number.parseInt(pageMatch[1], 10),
                    `Copilot Cited Page ${pageMatch[1]}`,
                  )
                }
              >
                Jump PDF #page={pageMatch[1]}
              </button>
            )}
            {timeMatch && (
              <button
                type="button"
                className="citation-pill"
                onClick={() =>
                  onSeekAudioSec(
                    Number.parseInt(timeMatch[1], 10) * 60 +
                      Number.parseInt(timeMatch[2], 10),
                  )
                }
              >
                Seek Audio {timeMatch[0]}
              </button>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div
      className="copilot-drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Live Voice Cross-Examination Copilot"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
    >
      <aside className="copilot-drawer-panel" data-testid="live-copilot-drawer">
        {/* Header */}
        <div className="sheet-panel-header">
          <div>
            <div className="sheet-panel-kicker">
              Gemini 3.8 Live · 16kHz PCM In / 24kHz PCM Out · us-central1
            </div>
            <h2 className="sheet-panel-title">Live Forensic Cross-Examination Copilot</h2>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <span className="status-badge tabular-mono">
              <span
                className={`status-dot ${
                  status === 'READY'
                    ? ''
                    : status === 'CONNECTING'
                      ? 'is-warn'
                      : 'is-critical'
                }`}
              />
              {status}
            </span>
            {status !== 'READY' && (
              <button
                type="button"
                className="btn-editorial"
                onClick={() => void reconnect()}
                title="Reconnect Live WebSocket"
              >
                <RefreshCw size={12} />
              </button>
            )}
            <button
              type="button"
              data-testid="close-live-copilot"
              className="btn-editorial"
              onClick={onClose}
              aria-label="Close Live Copilot drawer"
            >
              <X size={14} />
            </button>
          </div>
        </div>

        {/* Grounded Audit Context Strip */}
        <div
          style={{
            padding: '0.55rem 1rem',
            backgroundColor: 'var(--surface-secondary)',
            borderBottom: '1px solid var(--border-hairline)',
            fontSize: '0.74rem',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '0.5rem',
          }}
        >
          <span>
            Grounded on <strong>{report.company_name}</strong> ({report.fiscal_period}) ·{' '}
            <span className="tabular-mono">
              {report.discrepancy_cards.length} verified proofs
            </span>
          </span>
          {isCopilotSpeaking && (
            <span
              className="tabular-mono"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.3rem',
                fontWeight: 600,
                color: 'var(--text-primary)',
              }}
            >
              <Volume2 size={13} />
              24kHz Audio Playing
            </span>
          )}
        </div>

        {/* Quick Text Cross-Examination Prompts */}
        <div
          style={{
            padding: '0.65rem 1rem',
            borderBottom: '1px solid var(--border-hairline)',
            backgroundColor: 'var(--surface-primary)',
          }}
        >
          <div className="sheet-panel-kicker" style={{ marginBottom: '0.4rem' }}>
            <Sparkles size={11} style={{ display: 'inline', verticalAlign: '-1px', marginRight: '4px' }} />
            Quick Cross-Examination Prompts
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
            {quickPrompts.map((q, idx) => (
              <button
                key={idx}
                type="button"
                data-testid={`copilot-quick-prompt-${idx}`}
                className="btn-editorial"
                style={{
                  justifyContent: 'flex-start',
                  whiteSpace: 'normal',
                  textAlign: 'left',
                  fontWeight: 500,
                  fontSize: '0.74rem',
                  padding: '0.38rem 0.6rem',
                }}
                onClick={() => void sendTextPrompt(q)}
              >
                {q}
              </button>
            ))}
          </div>
        </div>

        {/* Streaming Transcript Feed */}
        <div className="copilot-transcript-feed">
          {transcripts.length === 0 ? (
            <div
              style={{
                margin: 'auto',
                textAlign: 'center',
                color: 'var(--text-secondary)',
                maxWidth: '340px',
                fontSize: '0.8rem',
              }}
            >
              <p className="editorial-serif" style={{ fontSize: '0.98rem', color: 'var(--text-primary)' }}>
                &ldquo;Cross-examine any executive claim, footnote risk, or Python Decimal basis-point calculation.&rdquo;
              </p>
              <p style={{ margin: 0 }}>
                Hold the microphone bar below to speak in real time (16kHz PCM) or select a cross-examination prompt above.
              </p>
            </div>
          ) : (
            transcripts.map((entry) => (
              <div
                key={entry.id}
                className={`transcript-bubble role-${entry.role}`}
              >
                <div
                  className="tabular-mono"
                  style={{
                    fontSize: '0.65rem',
                    textTransform: 'uppercase',
                    color: 'var(--text-secondary)',
                    marginBottom: '0.22rem',
                  }}
                >
                  {entry.role === 'user' ? 'Analyst Interrogation' : 'MarginCall Live Copilot'}
                  {!entry.finished ? ' · streaming…' : ''}
                </div>
                {renderCitedTranscriptText(entry.text)}
              </div>
            ))
          )}
          <div ref={feedEndRef} />
        </div>

        {errorMessage && (
          <div
            style={{
              padding: '0.45rem 1rem',
              backgroundColor: 'var(--sev-critical-bg)',
              borderTop: '1px solid var(--sev-critical-border)',
              color: 'var(--sev-critical-text)',
              fontSize: '0.73rem',
            }}
          >
            {errorMessage}
          </div>
        )}

        {/* Controls Footer: Hold-to-Talk Voice + Text Input */}
        <div
          style={{
            padding: '0.85rem 1rem',
            borderTop: '1px solid var(--border-hairline)',
            backgroundColor: 'var(--surface-primary)',
            display: 'flex',
            flexDirection: 'column',
            gap: '0.6rem',
          }}
        >
          <button
            type="button"
            data-testid="hold-to-talk-btn"
            className={`ptt-hold-button ${isRecordingVoice ? 'is-recording' : ''}`}
            onMouseDown={() => void startHoldToTalk()}
            onMouseUp={() => stopHoldToTalk()}
            onMouseLeave={() => {
              if (isRecordingVoice) {
                stopHoldToTalk();
              }
            }}
            onTouchStart={(e) => {
              e.preventDefault();
              void startHoldToTalk();
            }}
            onTouchEnd={(e) => {
              e.preventDefault();
              stopHoldToTalk();
            }}
          >
            {isRecordingVoice ? <MicOff size={15} /> : <Mic size={15} />}
            <span>
              {isRecordingVoice
                ? 'Streaming 16kHz PCM… Release to Send'
                : 'Hold to Talk (Voice Interrogation)'}
            </span>
            {isRecordingVoice && (
              <span
                className="tabular-mono"
                style={{ fontSize: '0.7rem', opacity: 0.9 }}
              >
                {Math.round(micLevel * 100)}%
              </span>
            )}
          </button>

          <form
            onSubmit={(e) => void handleTextSubmit(e)}
            style={{ display: 'flex', gap: '0.45rem' }}
          >
            <input
              type="text"
              data-testid="copilot-text-input"
              className="form-input"
              style={{ flex: 1 }}
              placeholder="Ask about a page citation, footnote, or bps spread…"
              value={promptInput}
              onChange={(e) => setPromptInput(e.target.value)}
            />
            <button
              type="submit"
              data-testid="copilot-send-btn"
              className="btn-editorial btn-editorial-primary"
            >
              <Send size={13} />
              Ask
            </button>
          </form>
        </div>
      </aside>
    </div>
  );
};
