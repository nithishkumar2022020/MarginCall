import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Mic, Pause, Play } from 'lucide-react';
import WaveSurfer from 'wavesurfer.js';
import RegionsPlugin from 'wavesurfer.js/dist/plugins/regions.js';
import { resolveAuditMediaUrl } from '../lib/firebase';
import {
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
  onOpenCopilot: () => void;
  isDark?: boolean;
}

const PLAYBACK_RATES = [1, 1.25, 1.5] as const;

function buildSilentWavDataUrl(durationSec: number): { url: string; peaks: number[] } {
  const safeDuration = Math.max(30, Math.min(240, Math.ceil(durationSec)));
  const sampleRate = 800;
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
      0.18 * (((i * 17) % 7) / 7);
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

function getRegionBandColor(
  severity?: SeverityLevel,
  isFocused = false,
  hedgingScore = 0.5,
): string {
  if (isFocused) {
    return 'rgba(225, 29, 72, 0.24)';
  }
  if (severity === 'CRITICAL') {
    return 'rgba(225, 29, 72, 0.14)';
  }
  if (severity === 'HIGH') {
    return 'rgba(217, 119, 6, 0.14)';
  }
  return hedgingScore >= 0.7
    ? 'rgba(244, 63, 94, 0.12)'
    : 'rgba(5, 150, 105, 0.08)';
}

export const WaveformAcousticPane: React.FC<WaveformAcousticPaneProps> = ({
  report,
  seekRequest,
  focusedCardId,
  onSelectCard,
  onOpenCopilot,
  isDark = false,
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

  const activeCard = useMemo(() => {
    const cards = report.discrepancy_cards || [];
    return cards.find((c) => c.card_id === focusedCardId) ?? cards[0] ?? null;
  }, [focusedCardId, report.discrepancy_cards]);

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

      (report.discrepancy_cards || []).forEach((card) => {
        const claim = card.audio_claim;
        const start = Math.max(0, Math.min(claim.audio_timestamp_sec, safeDur - 1));
        const end = Math.min(
          safeDur,
          Math.max(start + 3.5, claim.audio_end_sec || start + 10),
        );
        const isFocused = card.card_id === focusedCardId;

        regions.addRegion({
          id: `card-region-${card.card_id}`,
          start,
          end,
          color: getRegionBandColor(card.severity, isFocused, claim.vocal_hedging_score),
          drag: false,
          resize: false,
        });
      });
    },
    [focusedCardId, report.discrepancy_cards],
  );

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return undefined;
    }

    setIsReady(false);
    setIsPlaying(false);
    setCurrentTime(0);

    const regions = RegionsPlugin.create();

    const ws = WaveSurfer.create({
      container: el,
      height: 34,
      waveColor: isDark ? '#64748b' : '#94a3b8',
      progressColor: isDark ? '#60a5fa' : '#0f172a',
      cursorColor: isDark ? '#fb7185' : '#e11d48',
      cursorWidth: 2,
      barWidth: 2.5,
      barGap: 2,
      barRadius: 1.5,
      barHeight: 0.9,
      normalize: true,
      interact: true,
      plugins: [regions],
    });

    wsRef.current = ws;
    regionsRef.current = regions;

    let isDisposed = false;
    let fallbackAttempted = false;

    const isAbortError = (err: unknown): boolean => {
      if (!err) return false;
      const errName =
        typeof err === 'object' && 'name' in err
          ? String((err as { name?: unknown }).name ?? '')
          : '';
      const errMsg =
        typeof err === 'object' && 'message' in err
          ? String((err as { message?: unknown }).message ?? '')
          : String(err);
      return (
        errName === 'AbortError' ||
        /signal is aborted|aborted a request|user aborted|abort/i.test(errMsg)
      );
    };

    ws.on('ready', (dur) => {
      if (isDisposed) return;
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
      if (!isDisposed) setCurrentTime(time);
    });
    ws.on('play', () => {
      if (!isDisposed) setIsPlaying(true);
    });
    ws.on('pause', () => {
      if (!isDisposed) setIsPlaying(false);
    });
    ws.on('finish', () => {
      if (!isDisposed) setIsPlaying(false);
    });

    ws.on('error', (err) => {
      if (isDisposed || isAbortError(err)) return;
      if (!fallbackAttempted) {
        fallbackAttempted = true;
        const synthetic = buildSilentWavDataUrl(estimatedDuration);
        void ws
          .load(synthetic.url, [synthetic.peaks], estimatedDuration)
          .catch(() => undefined);
      }
    });

    regions.on('region-clicked', (region, e) => {
      if (isDisposed) return;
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

    void ws.load(resolvedAudioUrl).catch(() => undefined);

    return () => {
      isDisposed = true;
      wsRef.current = null;
      regionsRef.current = null;
      try {
        ws.unAll();
      } catch {
        // ignore
      }
      try {
        ws.destroy();
      } catch {
        // ignore
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resolvedAudioUrl, report.audit_id]);

  useEffect(() => {
    if (wsRef.current) {
      wsRef.current.setOptions({
        waveColor: isDark ? '#64748b' : '#94a3b8',
        progressColor: isDark ? '#60a5fa' : '#0f172a',
        cursorColor: isDark ? '#fb7185' : '#e11d48',
      });
    }
  }, [isDark]);

  useEffect(() => {
    if (isReady && regionsRef.current && duration > 0) {
      populateRegions(regionsRef.current, duration);
    }
  }, [duration, isReady, populateRegions]);

  useEffect(() => {
    if (!seekRequest) return;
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
    if (wsRef.current && isReady) {
      void wsRef.current.playPause().catch(() => undefined);
    }
  };

  const handleSpeedChange = (rate: number) => {
    setPlaybackRate(rate);
    if (wsRef.current && isReady) {
      wsRef.current.setPlaybackRate(rate);
    }
  };

  const trackTitle = activeCard
    ? `${activeCard.audio_claim.speaker_role} · ${activeCard.metric_name}`
    : `${report.company_name} Earnings Call`;
  const hesitationPct = activeCard
    ? Math.round((activeCard.audio_claim.vocal_hedging_score || 0) * 100)
    : 0;

  return (
    <aside
      className={`ev2-transport-deck ${isPlaying ? 'is-playing' : ''}`}
      aria-label="Call Audio Player"
    >
      <div className="ev2-deck-inner">
        <div className="ev2-deck-left">
          <button
            type="button"
            data-testid="waveform-play-pause"
            className={`ev2-play-btn ${isPlaying ? 'is-live-audio' : ''}`}
            onClick={handleTogglePlay}
            disabled={!isReady}
            aria-label={isPlaying ? 'Pause call audio' : 'Play call audio'}
            title={isPlaying ? 'Pause call audio' : 'Play call audio'}
          >
            {!isReady ? (
              <span className="e2-spinner" style={{ width: '14px', height: '14px' }} />
            ) : isPlaying ? (
              <Pause size={14} />
            ) : (
              <Play size={14} />
            )}
          </button>

          <div className="ev2-track-meta">
            <div className="ev2-track-title">{trackTitle}</div>
            <div
              className="ev2-track-sub tabular-mono"
              data-testid="waveform-timestamp-readout"
            >
              {formatMmSs(currentTime)} / {formatMmSs(duration || estimatedDuration)}
              {activeCard ? ` · ${hesitationPct}% unsure tone` : ''}
            </div>
          </div>
        </div>

        <div
          className="ev2-waveform-strip"
          title="Click anywhere on the audio wave to jump there"
        >
          <div ref={containerRef} data-testid="wavesurfer-container" />
        </div>

        <div className="ev2-deck-right">
          {PLAYBACK_RATES.map((rate) => (
            <button
              key={rate}
              type="button"
              data-testid={`playback-speed-${rate}x`}
              className={`speed-btn tabular-mono ${playbackRate === rate ? 'is-active' : ''}`}
              onClick={() => handleSpeedChange(rate)}
            >
              {rate}x
            </button>
          ))}

          <button
            type="button"
            className="ev2-copilot-trigger"
            onClick={onOpenCopilot}
          >
            <Mic size={13} />
            <span>Talk or Ask</span>
          </button>
        </div>
      </div>
    </aside>
  );
};
