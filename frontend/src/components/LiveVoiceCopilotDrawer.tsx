import React, { useEffect, useRef, useState } from 'react';
import { Mic, MicOff, RefreshCw, Send, Sparkles, Volume2, X } from 'lucide-react';
import { useLiveInterrogator } from '../hooks/useLiveInterrogator';
import type { AuditReport } from '../types/vericall';
import { classifyFriendlyError, MemojiCharacterBust } from './FriendlyAnimojiState';

interface LiveVoiceCopilotDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  report: AuditReport;
  onJumpPdfPage: (page: number, label?: string) => void;
  onSeekAudioSec: (seconds: number) => void;
}

const QUICK_PROMPTS_BY_DATASET: Record<string, string[]> = {
  US_10Q: [
    'In plain English, how does the CFO profit margin claim compare to the actual report?',
    'What is going on with the inventory buildup and Note 12 supplier financing on Page 9?',
    'Have executives used that same "temporary one-time" excuse in earlier quarters?',
  ],
  SEBI_LODR: [
    'Compare what they said on the call about margins against the consolidated ₹ Crores report.',
    'What fine-print risk is tucked away in the related-party footnotes?',
    'Where on the call did the speaker sound the most hesitant?',
  ],
  IPO_DRHP: [
    'Compare the customer payment timeline mentioned on the roadshow to the IPO prospectus.',
    'What hidden legal or lease risks are mentioned in the fine print?',
    'How healthy is their actual cash flow heading into the IPO?',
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

  const quickPrompts = React.useMemo(() => {
    const cards = report.discrepancy_cards || [];
    if (!report.is_showcase && cards.length > 0) {
      const generated = cards.slice(0, 3).map((c) => {
        const refPart = c.filing_reality.footnote_ref
          ? `${c.filing_reality.footnote_ref} (Page ${c.filing_reality.page_number})`
          : `Page ${c.filing_reality.page_number}`;
        return `Compare the spoken claim on ${c.metric_name.trim()} against ${refPart} in ${report.company_name}'s filing.`;
      });
      if (generated.length >= 2) {
        return generated;
      }
    }
    return QUICK_PROMPTS_BY_DATASET[report.dataset_key] ?? QUICK_PROMPTS_BY_DATASET.US_10Q;
  }, [report.company_name, report.dataset_key, report.discrepancy_cards, report.is_showcase]);

  const handleTextSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!promptInput.trim()) {
      return;
    }
    const text = promptInput;
    setPromptInput('');
    await sendTextPrompt(text);
  };

  const friendlyDrawerError = errorMessage
    ? classifyFriendlyError(errorMessage, 'VOICE_SHY')
    : null;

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
                    `Assistant Cited Page ${pageMatch[1]}`,
                  )
                }
              >
                Open Page {pageMatch[1]}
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
                Play Call at {timeMatch[0]}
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
      aria-label="Live Call Voice & Text Assistant"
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
            <div className="sheet-panel-kicker">Ask by Voice or Text</div>
            <h2 className="sheet-panel-title">Call Fact-Check Assistant</h2>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <span className="status-badge">
              {status === 'CONNECTING' ? (
                <span className="e2-spinner" style={{ width: '11px', height: '11px' }} />
              ) : (
                <span
                  className={`status-dot ${status === 'READY' ? '' : 'is-critical'}`}
                />
              )}
              <span>
                {status === 'READY'
                  ? 'Ready'
                  : status === 'CONNECTING'
                    ? 'Connecting…'
                    : 'Text Mode'}
              </span>
            </span>
            {status !== 'READY' && (
              <button
                type="button"
                className="btn-editorial"
                style={{ height: '28px', padding: '0 0.5rem' }}
                onClick={() => void reconnect()}
                title="Reconnect Live Voice"
              >
                <RefreshCw size={12} />
              </button>
            )}
            <button
              type="button"
              data-testid="close-live-copilot"
              className="btn-editorial"
              style={{ height: '28px', padding: '0 0.5rem' }}
              onClick={onClose}
              aria-label="Close assistant drawer"
            >
              <X size={14} />
            </button>
          </div>
        </div>

        {/* Context Strip */}
        <div className="copilot-context-strip">
          <span>
            Checking <strong>{report.company_name}</strong> ({report.fiscal_period})
          </span>
          {isCopilotSpeaking && (
            <span
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.3rem',
                fontWeight: 600,
                color: 'var(--e2-claim)',
              }}
            >
              <Volume2 size={13} />
              Speaking…
            </span>
          )}
        </div>

        {/* Quick Questions */}
        <div className="copilot-prompts-strip">
          <div className="sheet-panel-kicker" style={{ marginBottom: '0.4rem' }}>
            <Sparkles size={11} style={{ display: 'inline', verticalAlign: '-1px', marginRight: '4px' }} />
            One-Tap Questions
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
            {quickPrompts.map((q, idx) => (
              <button
                key={idx}
                type="button"
                data-testid={`copilot-quick-prompt-${idx}`}
                className="btn-editorial"
                style={{
                  height: 'auto',
                  justifyContent: 'flex-start',
                  whiteSpace: 'normal',
                  textAlign: 'left',
                  fontWeight: 500,
                  fontSize: '0.74rem',
                  padding: '0.42rem 0.65rem',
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
                color: 'var(--ink-secondary)',
                maxWidth: '330px',
                fontSize: '0.8rem',
              }}
            >
              <p className="editorial-serif" style={{ fontSize: '1rem', color: 'var(--ink-primary)' }}>
                &ldquo;Ask me about anything they promised on the call—I&apos;ll point you straight to the real page.&rdquo;
              </p>
              <p style={{ margin: 0 }}>
                Hold the mic button below to talk out loud, or tap any question above.
              </p>
            </div>
          ) : (
            transcripts.map((entry) => (
              <div
                key={entry.id}
                className={`transcript-bubble role-${entry.role}`}
              >
                <div
                  style={{
                    fontSize: '0.67rem',
                    fontWeight: 600,
                    color: 'var(--ink-muted)',
                    marginBottom: '0.22rem',
                  }}
                >
                  {entry.role === 'user' ? 'You' : 'MarginCall Assistant'}
                  {!entry.finished ? ' · typing…' : ''}
                </div>
                {renderCitedTranscriptText(entry.text)}
              </div>
            ))
          )}
          <div ref={feedEndRef} />
        </div>

        {/* Friendly Memoji Error Notice + Small Bracketed [CODE: reason] */}
        {friendlyDrawerError && (
          <div role="alert" className="copilot-error-strip">
            <MemojiCharacterBust kind={friendlyDrawerError.kind} compact />
            <div style={{ minWidth: 0, flex: 1 }}>
              <div style={{ fontSize: '0.78rem', fontWeight: 600, color: 'var(--ink-primary)' }}>
                {friendlyDrawerError.title}
              </div>
              <div style={{ fontSize: '0.72rem', color: 'var(--ink-secondary)', marginTop: '0.1rem' }}>
                {friendlyDrawerError.description}
              </div>
              <div className="e2-error-code-bracket tabular-mono" style={{ marginTop: '0.25rem' }}>
                [{friendlyDrawerError.code}: {friendlyDrawerError.reason}]
              </div>
            </div>
          </div>
        )}

        {/* Controls Footer */}
        <div className="copilot-footer-bar">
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
                ? 'Listening… Let Go to Send'
                : 'Hold to Talk Out Loud'}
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
              placeholder="Type a question in plain English…"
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
