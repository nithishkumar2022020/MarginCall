import { useCallback, useEffect, useRef, useState } from 'react';
import { getCurrentIdToken, resolveWsBaseUrl, signInTerminalGuest } from '../lib/firebase';

export type CopilotConnectionStatus = 'DISCONNECTED' | 'CONNECTING' | 'READY' | 'ERROR';

export interface CopilotTranscriptEntry {
  id: string;
  role: 'user' | 'copilot' | 'system';
  text: string;
  finished: boolean;
  timestampIso: string;
}

function downsampleTo16kInt16(input: Float32Array, inputSampleRate: number): Int16Array {
  if (inputSampleRate === 16000) {
    const out = new Int16Array(input.length);
    for (let i = 0; i < input.length; i += 1) {
      const clamped = Math.max(-1, Math.min(1, input[i]));
      out[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    }
    return out;
  }

  const ratio = inputSampleRate / 16000;
  const outLength = Math.max(1, Math.round(input.length / ratio));
  const out = new Int16Array(outLength);

  for (let i = 0; i < outLength; i += 1) {
    const srcPos = i * ratio;
    const idx0 = Math.floor(srcPos);
    const idx1 = Math.min(idx0 + 1, input.length - 1);
    const frac = srcPos - idx0;
    const interpolated = input[idx0] * (1 - frac) + input[idx1] * frac;
    const clamped = Math.max(-1, Math.min(1, interpolated));
    out[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
  }
  return out;
}

function int16ToBase64(pcm16: Int16Array): string {
  const bytes = new Uint8Array(pcm16.buffer, pcm16.byteOffset, pcm16.byteLength);
  let binary = '';
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const sub = bytes.subarray(i, i + chunkSize);
    binary += String.fromCharCode(...sub);
  }
  return window.btoa(binary);
}

function base64ToFloat32Pcm(b64: string): Float32Array {
  const binary = window.atob(b64);
  const byteLen = binary.length - (binary.length % 2);
  const bytes = new Uint8Array(byteLen);
  for (let i = 0; i < byteLen; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  const view = new DataView(bytes.buffer);
  const sampleCount = byteLen / 2;
  const float32 = new Float32Array(sampleCount);
  for (let i = 0; i < sampleCount; i += 1) {
    const sample = view.getInt16(i * 2, true);
    float32[i] = sample / 32768;
  }
  return float32;
}

export function useLiveInterrogator(auditId: string, isOpen: boolean) {
  const [status, setStatus] = useState<CopilotConnectionStatus>('DISCONNECTED');
  const [isRecordingVoice, setIsRecordingVoice] = useState<boolean>(false);
  const [isCopilotSpeaking, setIsCopilotSpeaking] = useState<boolean>(false);
  const [micLevel, setMicLevel] = useState<number>(0);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [transcripts, setTranscripts] = useState<CopilotTranscriptEntry[]>([]);

  const wsRef = useRef<WebSocket | null>(null);
  const playbackCtxRef = useRef<AudioContext | null>(null);
  const nextPlayTimeRef = useRef<number>(0);
  const activeSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());

  const micStreamRef = useRef<MediaStream | null>(null);
  const micCtxRef = useRef<AudioContext | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);

  const stopPlaybackImmediately = useCallback(() => {
    activeSourcesRef.current.forEach((src) => {
      try {
        src.stop();
        src.disconnect();
      } catch {
        // Already stopped
      }
    });
    activeSourcesRef.current.clear();
    nextPlayTimeRef.current = 0;
    setIsCopilotSpeaking(false);
  }, []);

  const enqueue24kPcmPlayback = useCallback((base64Audio: string) => {
    try {
      if (!playbackCtxRef.current || playbackCtxRef.current.state === 'closed') {
        const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        playbackCtxRef.current = new AudioCtx({ sampleRate: 24000 });
      }
      const ctx = playbackCtxRef.current;
      if (ctx.state === 'suspended') {
        void ctx.resume();
      }

      const samples = base64ToFloat32Pcm(base64Audio);
      if (samples.length === 0) {
        return;
      }

      const audioBuffer = ctx.createBuffer(1, samples.length, 24000);
      audioBuffer.getChannelData(0).set(samples);

      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(ctx.destination);

      const startAt = Math.max(ctx.currentTime + 0.015, nextPlayTimeRef.current);
      nextPlayTimeRef.current = startAt + audioBuffer.duration;

      activeSourcesRef.current.add(source);
      setIsCopilotSpeaking(true);

      source.onended = () => {
        activeSourcesRef.current.delete(source);
        if (activeSourcesRef.current.size === 0) {
          setIsCopilotSpeaking(false);
        }
      };

      source.start(startAt);
    } catch (err) {
      console.warn('[MarginCall Live Copilot] 24kHz PCM playback error:', err);
    }
  }, []);

  const upsertStreamingTranscript = useCallback(
    (role: 'user' | 'copilot', text: string, finished: boolean) => {
      if (!text) {
        return;
      }
      setTranscripts((prev) => {
        const lastIdx = prev.length - 1;
        if (lastIdx >= 0 && prev[lastIdx].role === role && !prev[lastIdx].finished) {
          const updated = [...prev];
          const prevText = updated[lastIdx].text;
          const mergedText = text.startsWith(prevText)
            ? text
            : prevText.endsWith(' ') || text.startsWith(' ')
              ? `${prevText}${text}`
              : `${prevText} ${text}`;
          updated[lastIdx] = {
            ...updated[lastIdx],
            text: mergedText.trim(),
            finished,
          };
          return updated;
        }
        return [
          ...prev,
          {
            id: `${role}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
            role,
            text: text.trim(),
            finished,
            timestampIso: new Date().toISOString(),
          },
        ];
      });
    },
    [],
  );

  const markLatestTurnsFinished = useCallback(() => {
    setTranscripts((prev) =>
      prev.map((entry) => (entry.finished ? entry : { ...entry, finished: true })),
    );
  }, []);

  const disconnectSocket = useCallback(() => {
    if (processorRef.current) {
      processorRef.current.disconnect();
      processorRef.current = null;
    }
    if (micStreamRef.current) {
      micStreamRef.current.getTracks().forEach((t) => t.stop());
      micStreamRef.current = null;
    }
    if (micCtxRef.current && micCtxRef.current.state !== 'closed') {
      void micCtxRef.current.close();
      micCtxRef.current = null;
    }
    setIsRecordingVoice(false);
    setMicLevel(0);

    stopPlaybackImmediately();

    if (wsRef.current) {
      try {
        wsRef.current.close();
      } catch {
        // Ignore close errors
      }
      wsRef.current = null;
    }
    setStatus('DISCONNECTED');
  }, [stopPlaybackImmediately]);

  const connectSocket = useCallback(async (): Promise<WebSocket | null> => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      return wsRef.current;
    }

    setErrorMessage(null);
    setStatus('CONNECTING');

    let token = await getCurrentIdToken();
    if (!token) {
      try {
        await signInTerminalGuest();
        token = await getCurrentIdToken();
      } catch {
        // Proceed with empty token if offline preview
      }
    }

    const wsBase = resolveWsBaseUrl();
    const url = `${wsBase}/api/audits/${encodeURIComponent(auditId)}/live?token=${encodeURIComponent(token ?? '')}`;

    return new Promise<WebSocket | null>((resolve) => {
      try {
        const ws = new WebSocket(url);
        wsRef.current = ws;
        let settled = false;

        ws.onopen = () => {
          setStatus('READY');
          if (!settled) {
            settled = true;
            resolve(ws);
          }
        };

        ws.onmessage = (evt) => {
          if (typeof evt.data !== 'string') {
            return;
          }
          try {
            const msg = JSON.parse(evt.data) as Record<string, unknown>;
            const frameType = String(msg.type ?? '');

            switch (frameType) {
              case 'ready':
                setStatus('READY');
                break;
              case 'audio_pcm16_24k':
                if (typeof msg.data === 'string' && msg.data.length > 0) {
                  enqueue24kPcmPlayback(msg.data);
                }
                break;
              case 'input_transcript':
                upsertStreamingTranscript(
                  'user',
                  String(msg.text ?? ''),
                  Boolean(msg.finished),
                );
                break;
              case 'output_transcript':
                upsertStreamingTranscript(
                  'copilot',
                  String(msg.text ?? ''),
                  Boolean(msg.finished),
                );
                break;
              case 'interrupted':
                stopPlaybackImmediately();
                markLatestTurnsFinished();
                break;
              case 'turn_complete':
                markLatestTurnsFinished();
                break;
              case 'error':
                setErrorMessage(String(msg.message ?? msg.detail ?? 'Live Copilot error'));
                break;
              default:
                break;
            }
          } catch {
            // Ignore malformed frames
          }
        };

        ws.onerror = () => {
          setStatus('ERROR');
          setErrorMessage(
            'Live Gemini 3.8 WebSocket unreachable. Ensure Service A is running and authenticated.',
          );
          if (!settled) {
            settled = true;
            resolve(null);
          }
        };

        ws.onclose = () => {
          if (wsRef.current === ws) {
            wsRef.current = null;
            setStatus((prev) => (prev === 'ERROR' ? 'ERROR' : 'DISCONNECTED'));
          }
          if (!settled) {
            settled = true;
            resolve(null);
          }
        };
      } catch (err) {
        setStatus('ERROR');
        setErrorMessage((err as Error).message);
        resolve(null);
      }
    });
  }, [
    auditId,
    enqueue24kPcmPlayback,
    markLatestTurnsFinished,
    stopPlaybackImmediately,
    upsertStreamingTranscript,
  ]);

  useEffect(() => {
    if (isOpen && auditId) {
      void connectSocket();
    } else {
      disconnectSocket();
    }
    return () => {
      disconnectSocket();
    };
  }, [auditId, isOpen, connectSocket, disconnectSocket]);

  const startHoldToTalk = useCallback(async () => {
    if (isRecordingVoice) {
      return;
    }
    setErrorMessage(null);
    stopPlaybackImmediately();

    const ws = await connectSocket();
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      setErrorMessage('Cannot capture voice: Live WebSocket is not connected.');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          sampleRate: 16000,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      micStreamRef.current = stream;

      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const micCtx = new AudioCtx({ sampleRate: 16000 });
      micCtxRef.current = micCtx;
      if (micCtx.state === 'suspended') {
        await micCtx.resume();
      }

      ws.send(JSON.stringify({ type: 'activity_start' }));
      setIsRecordingVoice(true);

      const sourceNode = micCtx.createMediaStreamSource(stream);
      const processor = micCtx.createScriptProcessor(2048, 1, 1);
      processorRef.current = processor;

      processor.onaudioprocess = (audioEvent) => {
        if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
          return;
        }
        const channelData = audioEvent.inputBuffer.getChannelData(0);

        let sumSq = 0;
        for (let i = 0; i < channelData.length; i += 1) {
          sumSq += channelData[i] * channelData[i];
        }
        const rms = Math.min(1, Math.sqrt(sumSq / channelData.length) * 4.5);
        setMicLevel(rms);

        const pcm16 = downsampleTo16kInt16(channelData, micCtx.sampleRate);
        const b64 = int16ToBase64(pcm16);
        wsRef.current.send(
          JSON.stringify({
            type: 'audio_pcm16_16k',
            data: b64,
          }),
        );
      };

      const silentGain = micCtx.createGain();
      silentGain.gain.value = 0;
      sourceNode.connect(processor);
      processor.connect(silentGain);
      silentGain.connect(micCtx.destination);
    } catch (err) {
      setIsRecordingVoice(false);
      setErrorMessage(
        `Microphone access unavailable (${(err as Error).message || 'permission denied'}). Use Quick Text Cross-Examination below.`,
      );
    }
  }, [connectSocket, isRecordingVoice, stopPlaybackImmediately]);

  const stopHoldToTalk = useCallback(() => {
    if (!isRecordingVoice) {
      return;
    }

    if (processorRef.current) {
      processorRef.current.disconnect();
      processorRef.current = null;
    }
    if (micStreamRef.current) {
      micStreamRef.current.getTracks().forEach((t) => t.stop());
      micStreamRef.current = null;
    }
    if (micCtxRef.current && micCtxRef.current.state !== 'closed') {
      void micCtxRef.current.close();
      micCtxRef.current = null;
    }

    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'activity_end' }));
    }

    setIsRecordingVoice(false);
    setMicLevel(0);
  }, [isRecordingVoice]);

  const sendTextPrompt = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) {
        return;
      }
      setErrorMessage(null);
      stopPlaybackImmediately();

      setTranscripts((prev) => [
        ...prev,
        {
          id: `user-txt-${Date.now()}`,
          role: 'user',
          text: trimmed,
          finished: true,
          timestampIso: new Date().toISOString(),
        },
      ]);

      const ws = await connectSocket();
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        setErrorMessage('Live WebSocket connection could not be established.');
        return;
      }

      ws.send(
        JSON.stringify({
          type: 'text',
          text: trimmed,
        }),
      );
    },
    [connectSocket, stopPlaybackImmediately],
  );

  return {
    status,
    isRecordingVoice,
    isCopilotSpeaking,
    micLevel,
    errorMessage,
    transcripts,
    reconnect: connectSocket,
    startHoldToTalk,
    stopHoldToTalk,
    sendTextPrompt,
    clearTranscripts: () => setTranscripts([]),
  };
}
