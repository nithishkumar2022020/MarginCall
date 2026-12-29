import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Pause, Play } from 'lucide-react';
import WaveSurfer from 'wavesurfer.js';
import RegionsPlugin from 'wavesurfer.js/dist/plugins/regions.js';
import TimelinePlugin from 'wavesurfer.js/dist/plugins/timeline.js';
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
    return 'rgba(153, 27, 27, 0.24)';
  }
  if (severity === 'CRITICAL') {
    return 'rgba(153, 27, 27, 0.12)';
  }
  if (severity === 'HIGH') {
    return 'rgba(146, 64, 14, 0.12)';
  }
  if (severity === 'MEDIUM') {
    return 'rgba(7, 89, 133, 0.12)';
  }
  return hedgingScore >= 0.7
    ? 'rgba(146, 64, 14, 0.08)'
    : 'rgba(22, 101, 52, 0.08)';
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

      (report.discrepancy_cards || []).forEach((card, idx) => {
        const claim = card.audio_claim;
        plottedClaimIds.add(claim.claim_id);
        const start = Math.max(0, Math.min(claim.audio_timestamp_sec, safeDur - 1));
        const end = Math.min(
          safeDur,
          Math.max(start + 3.5, claim.audio_end_sec || start + 10),
        );
        const isFocused = card.card_id === focusedCardId;

        const pinEl = document.createElement('div');
        pinEl.style.fontFamily = "'JetBrains Mono', monospace";
        pinEl.style.fontSize = '9.5px';
        pinEl.style.fontWeight = '600';
        pinEl.style.padding = '1px 4px';
        pinEl.style.borderRadius = '2px';
        pinEl.style.display = 'inline-block';
        pinEl.style.margin = '2px';
        pinEl.style.pointerEvents = 'none';
        pinEl.style.backgroundColor = isFocused ? '#1c1917' : '#fef2f2';
        pinEl.style.color = isFocused ? '#ffffff' : '#991b1b';
        pinEl.style.border = `1px solid ${isFocused ? '#1c1917' : '#fecaca'}`;
        pinEl.textContent = `#${idx + 1} · ${claim.timestamp_mm_ss}`;

        regions.addRegion({
          id: `card-region-${card.card_id}`,
          start,
          end,
          color: getRegionBandColor(card.severity, isFocused, claim.vocal_hedging_score),
          drag: false,
          resize: false,
          content: pinEl,
        });
      });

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
          color: getRegionBandColor(undefined, false, claim.vocal_hedging_score),
          drag: false,
          resize: false,
        });
      }
    },
    [focusedCardId, report.all_audio_claims, report.discrepancy_cards],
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
    const timeline = TimelinePlugin.create({
      height: 18,
      timeInterval: 15,
      primaryLabelInterval: 30,
      style: {
        fontSize: '10px',
        fontFamily: "'JetBrains Mono', ui-monospace, monospace",
        color: '#78716c',
      },
    });

    const ws = WaveSurfer.create({
      container: el,
      height: 58,
      waveColor: '#b5ada0',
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

    let isDisposed = false;
    let fallbackAttempted = false;

    const isAbortError = (err: unknown): boolean => {
      if (!err) {
        return false;
      }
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
      if (isDisposed) {
        return;
      }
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
      if (!isDisposed) {
        setCurrentTime(time);
      }
    });
    ws.on('play', () => {
      if (!isDisposed) {
        setIsPlaying(true);
      }
    });
    ws.on('pause', () => {
      if (!isDisposed) {
        setIsPlaying(false);
      }
    });
    ws.on('finish', () => {
      if (!isDisposed) {
        setIsPlaying(false);
      }
    });

    ws.on('error', (err) => {
      if (isDisposed || isAbortError(err)) {
        return;
      }
      if (!fallbackAttempted) {
        fallbackAttempted = true;
        const synthetic = buildSilentWavDataUrl(estimatedDuration);
        void ws
          .load(synthetic.url, [synthetic.peaks], estimatedDuration)
          .catch(() => undefined);
      }
    });

    regions.on('region-clicked', (region, e) => {
      if (isDisposed) {
        return;
      }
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
        // Ignore listener teardown errors
      }
      try {
        ws.destroy();
      } catch {
        // Ignore WaveSurfer abort errors on rapid tab switching
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resolvedAudioUrl, report.audit_id]);

  useEffect(() => {
    if (isReady && regionsRef.current && duration > 0) {
      populateRegions(regionsRef.current, duration);
    }
  }, [duration, isReady, populateRegions]);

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

  return (
    <div className="desk-audio-strip" aria-label="Earnings Call Recording Player">
      <div className="waveform-canvas-box">
        <div ref={containerRef} data-testid="wavesurfer-container" />
      </div>

      <div className="waveform-controls-bar">
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.55rem' }}>
          <button
            type="button"
            data-testid="waveform-play-pause"
            className="btn-editorial btn-editorial-primary"
            style={{ padding: '0.32rem 0.72rem', fontSize: '0.76rem' }}
            onClick={handleTogglePlay}
            disabled={!isReady}
          >
            {isPlaying ? <Pause size={12} /> : <Play size={12} />}
            {isPlaying ? 'Pause Call' : 'Play Call Audio'}
          </button>

          <span
            className="tabular-mono"
            data-testid="waveform-timestamp-readout"
            style={{ fontSize: '0.76rem', color: 'var(--ink-secondary)' }}
          >
            {formatMmSs(currentTime)} / {formatMmSs(duration || estimatedDuration)}
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
          <span style={{ fontSize: '0.72rem', color: 'var(--ink-muted)', marginRight: '0.25rem' }}>
            Shaded areas = voice hesitation · Speed:
          </span>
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
        </div>
      </div>
    </div>
  );
};
