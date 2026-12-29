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
  const waveCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const wsRef = useRef<WaveSurfer | null>(null);
  const regionsRef = useRef<RegionsPlugin | null>(null);
  const pendingSeekRef = useRef<AudioSeekRequest | null>(null);

  const [isReady, setIsReady] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playbackRate, setPlaybackRate] = useState<number>(1);

  // Live mutable refs so the 60fps canvas loop reads state with zero React re-renders
  const liveStateRef = useRef({
    isPlaying: false,
    currentTime: 0,
    totalDuration: 110,
    playbackRate: 1,
    isDark: false,
    hesitationSpans: [] as Array<{ startRatio: number; endRatio: number; isFocused: boolean }>,
  });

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

  const effectiveTotalDuration = duration || estimatedDuration;

  useEffect(() => {
    const safeDur = Math.max(effectiveTotalDuration, 1);
    const spans = (report.discrepancy_cards || []).map((card) => {
      const s = Math.max(0, Math.min(card.audio_claim.audio_timestamp_sec, safeDur - 1));
      const e = Math.min(
        safeDur,
        Math.max(s + 5, card.audio_claim.audio_end_sec || s + 11),
      );
      return {
        startRatio: s / safeDur,
        endRatio: e / safeDur,
        isFocused: card.card_id === focusedCardId,
      };
    });
    liveStateRef.current = {
      isPlaying,
      currentTime,
      totalDuration: safeDur,
      playbackRate,
      isDark,
      hesitationSpans: spans,
    };
  }, [
    currentTime,
    effectiveTotalDuration,
    focusedCardId,
    isDark,
    isPlaying,
    playbackRate,
    report.discrepancy_cards,
  ]);

  // 60fps Undulating Multi-Harmonic Wavy Visualizer (Idle gentle wave + Active speech surge)
  useEffect(() => {
    const canvas = waveCanvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext('2d');
    if (!ctx) return undefined;

    const reducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    let rafId = 0;
    let phase = 0;
    let smoothEnergy = 0.38;
    let lastTs = performance.now();

    const drawFrame = (now: number) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - lastTs) / 1000));
      lastTs = now;

      const st = liveStateRef.current;
      const targetEnergy = st.isPlaying ? 0.92 : 0.42;
      smoothEnergy += (targetEnergy - smoothEnergy) * Math.min(1, dt * 6);
      const phaseSpeed = (st.isPlaying ? 4.4 : 1.55) * st.playbackRate;
      if (!reducedMotion) {
        phase += dt * phaseSpeed;
      }

      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(120, Math.floor(rect.width));
      const h = Math.max(28, Math.floor(rect.height));
      if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
        canvas.width = Math.floor(w * dpr);
        canvas.height = Math.floor(h * dpr);
      }

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, w, h);

      const midY = h * 0.5;
      const progressRatio = Math.max(
        0,
        Math.min(1, st.currentTime / Math.max(1, st.totalDuration)),
      );
      const playheadX = progressRatio * w;

      // 1. Subtle neutral-slate marker bands behind claim windows (zero pink/red clutter)
      for (const sp of st.hesitationSpans) {
        const sx = sp.startRatio * w;
        const sw = Math.max(8, (sp.endRatio - sp.startRatio) * w);
        ctx.fillStyle = sp.isFocused
          ? st.isDark
            ? 'rgba(148, 163, 184, 0.14)'
            : 'rgba(15, 23, 42, 0.065)'
          : st.isDark
            ? 'rgba(148, 163, 184, 0.07)'
            : 'rgba(15, 23, 42, 0.035)';
        ctx.beginPath();
        ctx.roundRect(sx, 4, sw, h - 8, 4);
        ctx.fill();
      }

      // 2. Calm Slate-Indigo Undulating Sine Ribbons (keeps 'Talk or Ask' as the bold dark anchor)
      const ribbons = [
        {
          freq: 0.022,
          freq2: 0.049,
          speedMul: 1.0,
          amp: h * 0.27 * smoothEnergy,
          stroke: st.isDark ? 'rgba(148, 163, 184, 0.42)' : 'rgba(71, 85, 105, 0.32)',
          fill: st.isDark ? 'rgba(148, 163, 184, 0.08)' : 'rgba(100, 116, 139, 0.07)',
          lineW: 1.35,
        },
        {
          freq: 0.031,
          freq2: 0.017,
          speedMul: -1.28,
          amp: h * 0.21 * smoothEnergy,
          stroke: st.isDark ? 'rgba(129, 140, 248, 0.34)' : 'rgba(99, 102, 241, 0.24)',
          fill: st.isDark ? 'rgba(99, 102, 241, 0.06)' : 'rgba(99, 102, 241, 0.05)',
          lineW: 1.2,
        },
      ];

      const stepPx = 4;
      for (const rb of ribbons) {
        // Upper + lower mirrored fluid envelope
        ctx.beginPath();
        for (let x = 0; x <= w; x += stepPx) {
          const edgeTaper = Math.sin((x / w) * Math.PI);
          const yOff =
            (Math.sin(x * rb.freq + phase * rb.speedMul) * 0.62 +
              Math.cos(x * rb.freq2 - phase * rb.speedMul * 0.7) * 0.38) *
            rb.amp *
            (0.28 + 0.72 * edgeTaper);
          const y = midY + yOff;
          if (x === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = rb.stroke;
        ctx.lineWidth = rb.lineW;
        ctx.stroke();

        ctx.lineTo(w, midY);
        ctx.lineTo(0, midY);
        ctx.closePath();
        ctx.fillStyle = rb.fill;
        ctx.fill();
      }

      // 3. Undulating Wavy Acoustic Bars (combines real call cadence + live traveling wave)
      const barCount = Math.max(36, Math.min(84, Math.floor(w / 7)));
      const slotW = w / barCount;
      const barW = Math.max(2, Math.min(3.2, slotW * 0.46));

      for (let i = 0; i < barCount; i += 1) {
        const ratio = (i + 0.5) / barCount;
        const cx = ratio * w;
        const edgeEnv = 0.35 + 0.65 * Math.sin(ratio * Math.PI);
        const speechContour =
          0.35 +
          0.42 * Math.abs(Math.sin(i * 0.43 + 0.8)) +
          0.23 * Math.abs(Math.cos(i * 0.19));
        const liveWave =
          0.55 +
          0.45 *
            Math.sin(i * 0.32 - phase * 1.85) *
            Math.cos(i * 0.14 + phase * 0.95);

        const barAmp = Math.max(
          0.16,
          Math.min(0.92, speechContour * liveWave * edgeEnv * (0.58 + 0.55 * smoothEnergy)),
        );
        const barH = Math.max(4, barAmp * (h - 6));
        const by = midY - barH * 0.5;

        const inHesitation = st.hesitationSpans.some(
          (sp) => ratio >= sp.startRatio && ratio <= sp.endRatio,
        );
        const isPlayed = cx <= playheadX;

        if (isPlayed) {
          ctx.fillStyle = st.isDark ? '#e2e8f0' : '#1e293b';
        } else if (inHesitation) {
          ctx.fillStyle = st.isDark
            ? 'rgba(165, 180, 252, 0.58)'
            : 'rgba(71, 85, 105, 0.55)';
        } else {
          ctx.fillStyle = st.isDark
            ? 'rgba(148, 163, 184, 0.34)'
            : 'rgba(100, 116, 139, 0.34)';
        }

        ctx.beginPath();
        ctx.roundRect(cx - barW * 0.5, by, barW, barH, barW * 0.5);
        ctx.fill();
      }

      // 4. Crisp Slate-Indigo Playhead Cursor Line + Bead
      const clampedHeadX = Math.max(2, Math.min(w - 2, playheadX));
      ctx.strokeStyle = st.isDark ? '#f8fafc' : '#0f172a';
      ctx.lineWidth = 1.75;
      ctx.beginPath();
      ctx.moveTo(clampedHeadX, 3);
      ctx.lineTo(clampedHeadX, h - 3);
      ctx.stroke();

      ctx.fillStyle = st.isDark ? '#f8fafc' : '#0f172a';
      ctx.beginPath();
      ctx.arc(clampedHeadX, midY, 2.8, 0, Math.PI * 2);
      ctx.fill();

      ctx.restore();

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(drawFrame);
      }
    };

    rafId = window.requestAnimationFrame(drawFrame);
    return () => window.cancelAnimationFrame(rafId);
  }, []);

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
      height: 38,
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
    if (isReady && regionsRef.current && duration > 0) {
      populateRegions(regionsRef.current, duration);
    }
  }, [duration, isReady, populateRegions]);

  useEffect(() => {
    if (!seekRequest) return undefined;
    const ws = wsRef.current;
    if (!ws || !isReady) {
      pendingSeekRef.current = seekRequest;
      return undefined;
    }
    const maxDur = ws.getDuration() || duration || estimatedDuration;
    const targetSec = Math.max(0, Math.min(seekRequest.seconds, maxDur));
    ws.setTime(targetSec);
    setCurrentTime(targetSec);
    if (seekRequest.autoplay) {
      const playTimer = window.setTimeout(() => {
        void ws.play().catch(() => undefined);
      }, 170);
      return () => window.clearTimeout(playTimer);
    }
    return undefined;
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

  const callAverageHedgingPct = useMemo(() => {
    const claims =
      report.all_audio_claims && report.all_audio_claims.length > 0
        ? report.all_audio_claims
        : (report.discrepancy_cards || []).map((c) => c.audio_claim);
    if (claims.length === 0) return 0;
    const sum = claims.reduce((acc, c) => acc + (c.vocal_hedging_score || 0), 0);
    return Math.round((sum / claims.length) * 100);
  }, [report.all_audio_claims, report.discrepancy_cards]);

  const hesitationPct =
    currentTime >= 0.5 && activeCard
      ? Math.round((activeCard.audio_claim.vocal_hedging_score || 0) * 100)
      : callAverageHedgingPct;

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
              className="ev2-track-sub waveform-time-readout tabular-mono"
              data-testid="waveform-timestamp-readout"
            >
              {formatMmSs(currentTime)} / {formatMmSs(effectiveTotalDuration)}
              {hesitationPct > 0 ? ` · ${hesitationPct}% unsure tone` : ''}
            </div>
          </div>
        </div>

        <div
          className="ev2-waveform-strip"
          title="Click anywhere on the audio wave to jump there"
        >
          <canvas className="ev2-live-wave-canvas" ref={waveCanvasRef} aria-hidden="true" />
          <div
            ref={containerRef}
            className="ev2-ws-interact-layer"
            data-testid="wavesurfer-container"
          />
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
