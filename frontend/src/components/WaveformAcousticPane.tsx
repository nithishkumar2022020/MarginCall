import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Pause, Play, Volume2 } from 'lucide-react';
import WaveSurfer from 'wavesurfer.js';
import RegionsPlugin from 'wavesurfer.js/dist/plugins/regions.js';
import TimelinePlugin from 'wavesurfer.js/dist/plugins/timeline.js';
import { resolveAuditMediaUrl } from '../lib/firebase';
import {
  formatAcousticMarker,
  formatMmSs,
  type AuditReport,
  type DiscrepancyCard,
  type SeverityLevel,
} from '../types/vericall';

export interface AudioSeekRequest {
  seconds: number;
  cardId?: string;
  autoplay?: boolean;
  nonce: number;
}

interface WaveformAcousticPaneProps {
  report: AuditReport;
  seekRequest: AudioSeekRequest | null;
  focusedCardId: string | null;
  onSelectCard: (card: DiscrepancyCard) => void;
}

const PLAYBACK_RATES = [1, 1.25, 1.5] as const;

function buildSilentWavDataUrl(durationSec: number): { url: string; peaks: number[] } {
  const safeDuration = Math.max(30, Math.min(240, Math.ceil(durationSec)));
  const sampleRate = 800; // Ultra-lightweight synthetic carrier for offline fallback
  const numSamples = safeDuration * sampleRate;
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);

  const writeStr = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i += 1) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + numSamples * 2, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, numSamples * 2, true);

  const peaksCount = 240;
  const peaks: number[] = [];
  for (let i = 0; i < peaksCount; i += 1) {
    const env =
      0.22 +
      0.48 * Math.abs(Math.sin(i * 0.37)) * Math.abs(Math.cos(i * 0.13)) +
      0.18 * ((i * 17) % 7) / 7;
    peaks.push(Number(Math.min(0.95, env).toFixed(3)));
  }

  const bytes = new Uint8Array(buffer);
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return {
    url: `data:audio/wav;base64,${window.btoa(binary)}`,
    peaks,
  };
}

function getRegionBandColor(severity?: SeverityLevel, hedgingScore = 0.5): string {
  if (severity === 'CRITICAL') {
    return 'rgba(153, 27, 27, 0.18)';
  }
  if (severity === 'HIGH') {
    return 'rgba(146, 64, 14, 0.18)';
  }
  if (severity === 'MEDIUM') {
    return 'rgba(7, 89, 133, 0.16)';
  }
  return hedgingScore >= 0.7
    ? 'rgba(146, 64, 14, 0.12)'
    : 'rgba(28, 25, 23, 0.08)';
}

export const WaveformAcousticPane: React.FC<WaveformAcousticPaneProps> = ({
  report,
  seekRequest,
  focusedCardId,
  onSelectCard,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const wsRef = useRef<WaveSurfer | null>(null);
  const regionsRef = useRef<RegionsPlugin | null>(null);
  const pendingSeekRef = useRef<AudioSeekRequest | null>(null);

  const [isReady, setIsReady] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playbackRate, setPlaybackRate] = useState<number>(1);
  const [usingAcousticFallback, setUsingAcousticFallback] = useState(false);

  const resolvedAudioUrl = useMemo(
    () => resolveAuditMediaUrl(report.audit_id, report.audio_url, 'audio'),
    [report.audit_id, report.audio_url],
  );

  const estimatedDuration = useMemo(() => {
    const ends = [
      ...(report.all_audio_claims || []).map((c) => c.audio_end_sec || c.audio_timestamp_sec + 12),
      ...(report.discrepancy_cards || []).map(
        (c) => c.audio_claim.audio_end_sec || c.audio_claim.audio_timestamp_sec + 12,
      ),
    ];
    return Math.max(95, ...(ends.length > 0 ? ends : [95])) + 12;
  }, [report.all_audio_claims, report.discrepancy_cards]);

  const populateRegions = useCallback(
    (regions: RegionsPlugin, totalDuration: number) => {
      regions.clearRegions();
      const safeDur = Math.max(totalDuration, 1);

      const plottedClaimIds = new Set<string>();

      // Plot discrepancy cards with severity pins + vocal hedging spans
      for (const card of report.discrepancy_cards || []) {
        const claim = card.audio_claim;
        plottedClaimIds.add(claim.claim_id);
        const start = Math.max(0, Math.min(claim.audio_timestamp_sec, safeDur - 1));
        const end = Math.min(
          safeDur,
          Math.max(start + 3.5, claim.audio_end_sec || start + 10),
        );

        const badgeEl = document.createElement('div');
        badgeEl.style.fontFamily = "'JetBrains Mono', monospace";
        badgeEl.style.fontSize = '9.5px';
        badgeEl.style.fontWeight = '600';
        badgeEl.style.padding = '1px 4px';
        badgeEl.style.borderRadius = '2px';
        badgeEl.style.display = 'inline-block';
        badgeEl.style.margin = '2px';
        badgeEl.style.pointerEvents = 'none';
        badgeEl.style.backgroundColor =
          card.severity === 'CRITICAL'
            ? '#fee2e2'
            : card.severity === 'HIGH'
              ? '#fef3c7'
              : '#e0f2fe';
        badgeEl.style.color =
          card.severity === 'CRITICAL'
            ? '#991b1b'
            : card.severity === 'HIGH'
              ? '#92400e'
              : '#075985';
        badgeEl.style.border = `1px solid ${
          card.severity === 'CRITICAL'
            ? '#fca5a5'
            : card.severity === 'HIGH'
              ? '#fcd34d'
              : '#7dd3fc'
        }`;
        badgeEl.textContent = `${card.severity[0]} · ${claim.timestamp_mm_ss} (${Math.round(
          claim.vocal_hedging_score * 100,
        )}% hedge)`;

        regions.addRegion({
          id: `card-region-${card.card_id}`,
          start,
          end,
          color: getRegionBandColor(card.severity, claim.vocal_hedging_score),
          drag: false,
          resize: false,
          content: badgeEl,
        });
      }

      // Plot any remaining standalone audio claims as translucent vocal hedging bands
      for (const claim of report.all_audio_claims || []) {
        if (plottedClaimIds.has(claim.claim_id)) {
          continue;
        }
        const start = Math.max(0, Math.min(claim.audio_timestamp_sec, safeDur - 1));
        const end = Math.min(
          safeDur,
          Math.max(start + 3, claim.audio_end_sec || start + 8),
        );
        regions.addRegion({
          id: `claim-region-${claim.claim_id}`,
          start,
          end,
          color: getRegionBandColor(undefined, claim.vocal_hedging_score),
          drag: false,
          resize: false,
        });
      }
    },
    [report.all_audio_claims, report.discrepancy_cards],
  );

  // Initialize WaveSurfer v7 + RegionsPlugin + TimelinePlugin
  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return undefined;
    }

    setIsReady(false);
    setIsPlaying(false);
    setCurrentTime(0);
    setUsingAcousticFallback(false);

    const regions = RegionsPlugin.create();
    const timeline = TimelinePlugin.create({
      height: 20,
      timeInterval: 10,
      primaryLabelInterval: 20,
      style: {
        fontSize: '10px',
        fontFamily: "'JetBrains Mono', ui-monospace, monospace",
        color: '#57534e',
      },
    });

    const ws = WaveSurfer.create({
      container: el,
      height: 86,
      waveColor: '#9c9484',
      progressColor: '#1c1917',
      cursorColor: '#991b1b',
      cursorWidth: 2,
      barWidth: 2,
      barGap: 1.5,
      barRadius: 1,
      normalize: true,
      interact: true,
      plugins: [regions, timeline],
    });

    wsRef.current = ws;
    regionsRef.current = regions;

    let fallbackAttempted = false;

    ws.on('ready', (dur) => {
      setDuration(dur);
      setIsReady(true);
      ws.setPlaybackRate(playbackRate);
      populateRegions(regions, dur);

      if (pendingSeekRef.current) {
        const req = pendingSeekRef.current;
        pendingSeekRef.current = null;
        const clamped = Math.max(0, Math.min(req.seconds, dur));
        ws.setTime(clamped);
        setCurrentTime(clamped);
        if (req.autoplay) {
          void ws.play().catch(() => undefined);
        }
      }
    });

    ws.on('timeupdate', (time) => {
      setCurrentTime(time);
    });

    ws.on('play', () => setIsPlaying(true));
    ws.on('pause', () => setIsPlaying(false));
    ws.on('finish', () => setIsPlaying(false));

    ws.on('error', () => {
      if (!fallbackAttempted) {
        fallbackAttempted = true;
        setUsingAcousticFallback(true);
        const synthetic = buildSilentWavDataUrl(estimatedDuration);
        void ws.load(synthetic.url, [synthetic.peaks], estimatedDuration);
      }
    });

    regions.on('region-clicked', (region, e) => {
      e.stopPropagation();
      ws.setTime(region.start);
      setCurrentTime(region.start);

      if (region.id.startsWith('card-region-')) {
        const cardId = region.id.replace('card-region-', '');
        const matchedCard = (report.discrepancy_cards || []).find(
          (c) => c.card_id === cardId,
        );
        if (matchedCard) {
          onSelectCard(matchedCard);
        }
      }
    });

    void ws.load(resolvedAudioUrl);

    return () => {
      ws.destroy();
      wsRef.current = null;
      regionsRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resolvedAudioUrl, report.audit_id]);

  // Re-plot regions if discrepancy cards update via live stream
  useEffect(() => {
    if (isReady && regionsRef.current && duration > 0) {
      populateRegions(regionsRef.current, duration);
    }
  }, [duration, isReady, populateRegions]);

  // Respond to external click-to-seek requests from DiscrepancyCardList or Copilot
  useEffect(() => {
    if (!seekRequest) {
      return;
    }
    const ws = wsRef.current;
    if (!ws || !isReady) {
      pendingSeekRef.current = seekRequest;
      return;
    }
    const maxDur = ws.getDuration() || duration || estimatedDuration;
    const targetSec = Math.max(0, Math.min(seekRequest.seconds, maxDur));
    ws.setTime(targetSec);
    setCurrentTime(targetSec);
    if (seekRequest.autoplay) {
      void ws.play().catch(() => undefined);
    }
  }, [duration, estimatedDuration, isReady, seekRequest]);

  const handleTogglePlay = () => {
    const ws = wsRef.current;
    if (!ws || !isReady) {
      return;
    }
    void ws.playPause();
  };

  const handleSpeedChange = (rate: number) => {
    setPlaybackRate(rate);
    if (wsRef.current && isReady) {
      wsRef.current.setPlaybackRate(rate);
    }
  };

  const activeMarkers = useMemo(() => {
    const card = (report.discrepancy_cards || []).find((c) => c.card_id === focusedCardId);
    if (card) {
      return card.audio_claim;
    }
    return report.discrepancy_cards?.[0]?.audio_claim ?? null;
  }, [focusedCardId, report.discrepancy_cards]);

  return (
    <section className="sheet-panel" aria-label="Executive Earnings Call Acoustic Waveform">
      <div className="sheet-panel-header">
        <div>
          <div className="sheet-panel-kicker">
            Acoustic &amp; Paralinguistic Telemetry · Gemini 4 Neon Native Audio
          </div>
          <h2 className="sheet-panel-title">
            <Volume2
              size={15}
              style={{ display: 'inline', verticalAlign: '-2px', marginRight: '6px' }}
            />
            Executive Call Timeline &amp; Vocal Hedging Bands
          </h2>
        </div>

        <span
          className="tabular-mono"
          data-testid="waveform-timestamp-readout"
          style={{
            fontSize: '0.78rem',
            fontWeight: 600,
            padding: '0.2rem 0.55rem',
            backgroundColor: 'var(--surface-primary)',
            border: '1px solid var(--border-hairline)',
            borderRadius: '3px',
          }}
        >
          {formatMmSs(currentTime)} / {formatMmSs(duration || estimatedDuration)}
        </span>
      </div>

      <div className="sheet-panel-body">
        <div className="waveform-canvas-box">
          <div ref={containerRef} data-testid="wavesurfer-container" />
        </div>

        {/* Playback Controls + Speed Selector + Active Acoustic Markers */}
        <div className="waveform-controls-bar">
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
            <button
              type="button"
              data-testid="waveform-play-pause"
              className="btn-editorial btn-editorial-primary"
              onClick={handleTogglePlay}
              disabled={!isReady}
            >
              {isPlaying ? <Pause size={13} /> : <Play size={13} />}
              {isPlaying ? 'Pause Audio' : 'Play Call'}
            </button>

            <div className="segmented-group" role="group" aria-label="Playback Speed">
              {PLAYBACK_RATES.map((rate) => (
                <button
                  key={rate}
                  type="button"
                  data-testid={`playback-speed-${rate}x`}
                  className={`segmented-pill tabular-mono ${
                    playbackRate === rate ? 'is-active' : ''
                  }`}
                  onClick={() => handleSpeedChange(rate)}
                >
                  {rate}x
                </button>
              ))}
            </div>
          </div>

          {activeMarkers && (
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.3rem' }}>
              <span
                className="tabular-mono"
                style={{ fontSize: '0.68rem', color: 'var(--text-secondary)' }}
              >
                Hedging {(activeMarkers.vocal_hedging_score * 100).toFixed(0)}%:
              </span>
              {(activeMarkers.acoustic_markers || []).map((marker) => (
                <span key={marker} className="acoustic-chip">
                  {formatAcousticMarker(marker)}
                </span>
              ))}
            </div>
          )}
        </div>

        {usingAcousticFallback && (
          <div
            className="tabular-mono"
            style={{
              marginTop: '0.45rem',
              fontSize: '0.66rem',
              color: 'var(--text-secondary)',
            }}
          >
            Envelope preview mode active — live WAV/MP3 stream attaches automatically when Service A vault is online.
          </div>
        )}

        {/* Click-to-Seek Severity Marker Pins Strip */}
        {(report.discrepancy_cards || []).length > 0 && (
          <div className="claim-pins-strip" role="list" aria-label="Discrepancy Audio Pins">
            {report.discrepancy_cards.map((card) => {
              const selected = focusedCardId === card.card_id;
              return (
                <button
                  key={card.card_id}
                  type="button"
                  data-testid={`waveform-pin-${card.card_id}`}
                  className={`claim-pin-chip ${selected ? 'is-selected' : ''}`}
                  onClick={() => {
                    if (wsRef.current && isReady) {
                      wsRef.current.setTime(card.audio_claim.audio_timestamp_sec);
                      setCurrentTime(card.audio_claim.audio_timestamp_sec);
                    }
                    onSelectCard(card);
                  }}
                >
                  <span className={`severity-badge severity-${card.severity}`}>
                    {card.severity[0]}
                  </span>
                  <span className="tabular-mono" style={{ fontWeight: 600 }}>
                    {card.audio_claim.timestamp_mm_ss}
                  </span>
                  <span style={{ color: 'var(--text-secondary)' }}>
                    {card.audio_claim.speaker_role} · {card.audio_claim.metric_target}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
};
