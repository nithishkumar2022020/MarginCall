import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { EDITORIAL_FALLBACK_SHOWCASES } from '../data/editorialFallbackShowcases';
import {
  getCurrentIdToken,
  resolveApiBaseUrl,
  signInTerminalGuest,
  subscribeToAuditReport,
  subscribeToShowcaseAudits,
  writeAuthenticatedFeedbackDoc,
} from '../lib/firebase';
import type {
  AuditReport,
  DatasetKey,
  PipelineStageEvent,
  SeededFeedbackTag,
} from '../types/vericall';

export type LedgerSourceMode = 'LIVE_FIRESTORE' | 'LIVE_REST' | 'OFFLINE_PREVIEW';

export interface RunAuditParams {
  datasetKey: DatasetKey;
  mode: 'fast' | 'thorough';
  companyName?: string;
  ticker?: string;
  fiscalPeriod?: string;
  pdfFile?: File | null;
  audioFile?: File | null;
}

function isAuditReportShape(obj: unknown): obj is AuditReport {
  if (!obj || typeof obj !== 'object') {
    return false;
  }
  const candidate = obj as Record<string, unknown>;
  return (
    typeof candidate.audit_id === 'string' &&
    typeof candidate.dataset_key === 'string' &&
    Array.isArray(candidate.discrepancy_cards)
  );
}

function extractAuditList(payload: unknown): Array<Partial<AuditReport> & { audit_id: string }> {
  if (Array.isArray(payload)) {
    return payload.filter(
      (item): item is Partial<AuditReport> & { audit_id: string } =>
        Boolean(item && typeof item === 'object' && typeof (item as { audit_id?: unknown }).audit_id === 'string'),
    );
  }
  if (payload && typeof payload === 'object') {
    const rec = payload as Record<string, unknown>;
    const nested = rec.audits ?? rec.items ?? rec.results;
    if (Array.isArray(nested)) {
      return extractAuditList(nested);
    }
  }
  return [];
}

export function useAuditPipeline() {
  const [selectedDataset, setSelectedDataset] = useState<DatasetKey>('US_10Q');
  const [showcaseByDataset, setShowcaseByDataset] = useState<Partial<Record<DatasetKey, AuditReport>>>({});
  const [customAuditReport, setCustomAuditReport] = useState<AuditReport | null>(null);
  const [customReportsHistory, setCustomReportsHistory] = useState<AuditReport[]>([]);
  const [activeAuditId, setActiveAuditId] = useState<string>('');
  const [sourceMode, setSourceMode] = useState<LedgerSourceMode>('OFFLINE_PREVIEW');
  const [isLoadingInitial, setIsLoadingInitial] = useState<boolean>(true);
  const [isRunningAudit, setIsRunningAudit] = useState<boolean>(false);
  const [liveStageEvents, setLiveStageEvents] = useState<PipelineStageEvent[]>([]);
  const [optimisticFeedback, setOptimisticFeedback] = useState<Record<string, Record<string, number>>>({});
  const [votedKeys, setVotedKeys] = useState<Record<string, boolean>>({});
  const [pipelineError, setPipelineError] = useState<string | null>(null);

  const streamAbortRef = useRef<AbortController | null>(null);
  const apiBase = useMemo(() => resolveApiBaseUrl(), []);

  const fetchSingleAudit = useCallback(
    async (auditId: string): Promise<AuditReport | null> => {
      try {
        const token = await getCurrentIdToken();
        const headers: Record<string, string> = { Accept: 'application/json' };
        if (token) {
          headers.Authorization = `Bearer ${token}`;
        }
        const res = await fetch(`${apiBase}/api/audits/${encodeURIComponent(auditId)}`, {
          headers,
        });
        if (!res.ok) {
          return null;
        }
        const json = (await res.json()) as unknown;
        if (isAuditReportShape(json)) {
          return json;
        }
        if (json && typeof json === 'object' && isAuditReportShape((json as Record<string, unknown>).report)) {
          return (json as { report: AuditReport }).report;
        }
        return null;
      } catch {
        return null;
      }
    },
    [apiBase],
  );

  // Discover showcase audits via both REST `/api/audits` and Firestore `where('is_showcase', '==', true)`
  useEffect(() => {
    let cancelled = false;

    const unsubFirestore = subscribeToShowcaseAudits((reports) => {
      if (cancelled || reports.length === 0) {
        return;
      }
      setShowcaseByDataset((prev) => {
        const next = { ...prev };
        for (const rep of reports) {
          if (rep.dataset_key) {
            next[rep.dataset_key] = rep;
          }
        }
        return next;
      });
      setSourceMode('LIVE_FIRESTORE');
      setIsLoadingInitial(false);
    });

    (async () => {
      try {
        const token = await getCurrentIdToken();
        const headers: Record<string, string> = { Accept: 'application/json' };
        if (token) {
          headers.Authorization = `Bearer ${token}`;
        }
        const res = await fetch(`${apiBase}/api/audits`, { headers });
        if (!res.ok) {
          if (!cancelled) {
            setIsLoadingInitial(false);
          }
          return;
        }
        const raw = (await res.json()) as unknown;
        const summaries = extractAuditList(raw);
        if (summaries.length === 0) {
          if (!cancelled) {
            setIsLoadingInitial(false);
          }
          return;
        }

        const hydrated: Partial<Record<DatasetKey, AuditReport>> = {};
        for (const item of summaries) {
          const dsKey = item.dataset_key as DatasetKey | undefined;
          if (!dsKey || hydrated[dsKey]) {
            continue;
          }
          if (isAuditReportShape(item)) {
            hydrated[dsKey] = item;
          } else {
            const full = await fetchSingleAudit(item.audit_id);
            if (full) {
              hydrated[dsKey] = full;
            }
          }
        }

        if (!cancelled && Object.keys(hydrated).length > 0) {
          setShowcaseByDataset((prev) => ({ ...hydrated, ...prev }));
          setSourceMode((prev) => (prev === 'LIVE_FIRESTORE' ? 'LIVE_FIRESTORE' : 'LIVE_REST'));
        }
      } catch {
        // Offline or backend not booted yet; fallback showcase keeps terminal functional
      } finally {
        if (!cancelled) {
          setIsLoadingInitial(false);
        }
      }
    })();

    return () => {
      cancelled = true;
      unsubFirestore();
    };
  }, [apiBase, fetchSingleAudit]);

  // Determine the active AuditReport
  const activeReport: AuditReport = useMemo(() => {
    const base =
      (customAuditReport &&
      (customAuditReport.audit_id === activeAuditId ||
        customAuditReport.dataset_key === selectedDataset)
        ? customAuditReport
        : null) ??
      showcaseByDataset[selectedDataset] ??
      EDITORIAL_FALLBACK_SHOWCASES[selectedDataset];

    const extraCounts = optimisticFeedback[base.audit_id];
    const mergedFeedback = extraCounts
      ? { ...base.feedback_counts, ...extraCounts }
      : base.feedback_counts;

    const mergedEvents =
      liveStageEvents.length > 0 && isRunningAudit ? liveStageEvents : base.pipeline_events;

    return {
      ...base,
      feedback_counts: mergedFeedback,
      pipeline_events: mergedEvents,
    };
  }, [
    activeAuditId,
    customAuditReport,
    isRunningAudit,
    liveStageEvents,
    optimisticFeedback,
    selectedDataset,
    showcaseByDataset,
  ]);

  const recordCustomReport = useCallback((rep: AuditReport) => {
    setCustomAuditReport(rep);
    setCustomReportsHistory((prev) => {
      const rest = prev.filter((item) => item.audit_id !== rep.audit_id);
      return [rep, ...rest].slice(0, 12);
    });
  }, []);

  // Attach live Firestore `onSnapshot` listener on `audits/{auditId}` whenever viewing a real audit
  useEffect(() => {
    const targetId = activeAuditId || activeReport.audit_id;
    if (!targetId || targetId.endsWith('-preview')) {
      return undefined;
    }

    const unsub = subscribeToAuditReport(targetId, (updated) => {
      setSourceMode('LIVE_FIRESTORE');
      if (updated.is_showcase && updated.dataset_key) {
        setShowcaseByDataset((prev) => ({ ...prev, [updated.dataset_key]: updated }));
      } else {
        recordCustomReport(updated);
      }
      if (updated.pipeline_events?.length) {
        setLiveStageEvents(updated.pipeline_events);
      }
    });

    return () => {
      unsub();
    };
  }, [activeAuditId, activeReport.audit_id, recordCustomReport]);

  const availableReports: AuditReport[] = useMemo(() => {
    const baseOrder: DatasetKey[] = ['US_10Q', 'SEBI_LODR', 'IPO_DRHP'];
    const showcaseList = baseOrder.map(
      (key) => showcaseByDataset[key] ?? EDITORIAL_FALLBACK_SHOWCASES[key],
    );
    const seenIds = new Set(showcaseList.map((r) => r.audit_id));
    const extras = customReportsHistory.filter((r) => !seenIds.has(r.audit_id));
    return [...extras, ...showcaseList];
  }, [customReportsHistory, showcaseByDataset]);

  const selectExistingReport = useCallback((rep: AuditReport) => {
    setPipelineError(null);
    if (rep.is_showcase || rep.audit_id.startsWith('showcase')) {
      setSelectedDataset(rep.dataset_key);
      setCustomAuditReport(null);
      setActiveAuditId('');
    } else {
      setSelectedDataset(rep.dataset_key);
      setCustomAuditReport(rep);
      setActiveAuditId(rep.audit_id);
    }
  }, []);

  const selectDataset = useCallback((dataset: DatasetKey) => {
    setSelectedDataset(dataset);
    setCustomAuditReport(null);
    setActiveAuditId('');
    setPipelineError(null);
  }, []);

  const connectAuditSseStream = useCallback(
    async (auditId: string, token: string | null) => {
      streamAbortRef.current?.abort();
      const abortController = new AbortController();
      streamAbortRef.current = abortController;

      const streamUrl = token
        ? `${apiBase}/api/audits/${encodeURIComponent(auditId)}/stream?token=${encodeURIComponent(token)}`
        : `${apiBase}/api/audits/${encodeURIComponent(auditId)}/stream`;

      try {
        const headers: Record<string, string> = { Accept: 'text/event-stream' };
        if (token) {
          headers.Authorization = `Bearer ${token}`;
        }

        const response = await fetch(streamUrl, {
          headers,
          signal: abortController.signal,
        });

        if (!response.ok || !response.body) {
          const polled = await fetchSingleAudit(auditId);
          if (polled) {
            setCustomAuditReport(polled);
            setSourceMode((prev) => (prev === 'LIVE_FIRESTORE' ? 'LIVE_FIRESTORE' : 'LIVE_REST'));
          }
          setIsRunningAudit(false);
          return;
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let currentEventName = 'message';

        while (true) {
          const { value, done } = await reader.read();
          if (done) {
            break;
          }
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split(/\r?\n/);
          buffer = lines.pop() ?? '';

          for (const rawLine of lines) {
            const line = rawLine.trim();
            if (!line) {
              currentEventName = 'message';
              continue;
            }
            if (line.startsWith('event:')) {
              currentEventName = line.slice(6).trim();
              continue;
            }
            if (line.startsWith('data:')) {
              const dataStr = line.slice(5).trim();
              if (!dataStr || dataStr === '[DONE]') {
                continue;
              }
              try {
                const parsed = JSON.parse(dataStr) as Record<string, unknown>;
                if (isAuditReportShape(parsed)) {
                  setCustomAuditReport(parsed);
                  setSourceMode((prev) =>
                    prev === 'LIVE_FIRESTORE' ? 'LIVE_FIRESTORE' : 'LIVE_REST',
                  );
                  setIsRunningAudit(false);
                } else if (isAuditReportShape(parsed.report)) {
                  setCustomAuditReport(parsed.report);
                  setSourceMode((prev) =>
                    prev === 'LIVE_FIRESTORE' ? 'LIVE_FIRESTORE' : 'LIVE_REST',
                  );
                  setIsRunningAudit(false);
                } else if (typeof parsed.stage === 'string' && typeof parsed.status === 'string') {
                  const stageEvt = parsed as unknown as PipelineStageEvent;
                  setLiveStageEvents((prev) => {
                    const idx = prev.findIndex((e) => e.stage === stageEvt.stage);
                    if (idx >= 0) {
                      const copy = [...prev];
                      copy[idx] = stageEvt;
                      return copy;
                    }
                    return [...prev, stageEvt];
                  });
                  if (stageEvt.stage === 'SEALED' && stageEvt.status === 'COMPLETED') {
                    const finalDoc = await fetchSingleAudit(auditId);
                    if (finalDoc) {
                      setCustomAuditReport(finalDoc);
                      setSourceMode((prev) =>
                        prev === 'LIVE_FIRESTORE' ? 'LIVE_FIRESTORE' : 'LIVE_REST',
                      );
                    }
                    setIsRunningAudit(false);
                  }
                } else if (currentEventName === 'complete') {
                  const finalDoc = await fetchSingleAudit(auditId);
                  if (finalDoc) {
                    setCustomAuditReport(finalDoc);
                    setSourceMode((prev) =>
                      prev === 'LIVE_FIRESTORE' ? 'LIVE_FIRESTORE' : 'LIVE_REST',
                    );
                  }
                  setIsRunningAudit(false);
                } else if (currentEventName === 'error' || typeof parsed.error === 'string') {
                  setPipelineError(String(parsed.error || parsed.detail || 'Audit stream error'));
                  setIsRunningAudit(false);
                }
              } catch {
                // Ignore non-JSON keepalive comments
              }
            }
          }
        }

        const finalCheck = await fetchSingleAudit(auditId);
        if (finalCheck) {
          setCustomAuditReport(finalCheck);
          setSourceMode((prev) => (prev === 'LIVE_FIRESTORE' ? 'LIVE_FIRESTORE' : 'LIVE_REST'));
        }
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          const fallbackFetch = await fetchSingleAudit(auditId);
          if (fallbackFetch) {
            setCustomAuditReport(fallbackFetch);
          }
        }
      } finally {
        setIsRunningAudit(false);
      }
    },
    [apiBase, fetchSingleAudit],
  );

  const runLiveAudit = useCallback(
    async (params: RunAuditParams): Promise<boolean> => {
      setPipelineError(null);
      setIsRunningAudit(true);
      setSelectedDataset(params.datasetKey);
      setLiveStageEvents([
        {
          stage: 'SECURITY_SCREEN',
          status: 'RUNNING',
          detail: 'Screening filing & audio inputs via Model Armor & Cloud SDP...',
          timestamp_iso: new Date().toISOString(),
          critic_pass: 0,
        },
      ]);

      try {
        let token = await getCurrentIdToken();
        if (!token) {
          await signInTerminalGuest();
          token = await getCurrentIdToken();
        }

        const authHeaders: Record<string, string> = {};
        if (token) {
          authHeaders.Authorization = `Bearer ${token}`;
        }

        let res: Response;
        const hasFiles = Boolean(params.pdfFile || params.audioFile);

        const buildFormData = () => {
          const fd = new FormData();
          fd.append('dataset_key', params.datasetKey);
          fd.append('mode', params.mode);
          if (params.companyName?.trim()) {
            fd.append('company_name', params.companyName.trim());
          }
          if (params.ticker?.trim()) {
            fd.append('ticker', params.ticker.trim());
          }
          if (params.fiscalPeriod?.trim()) {
            fd.append('fiscal_period', params.fiscalPeriod.trim());
          }
          if (params.pdfFile) {
            fd.append('pdf_file', params.pdfFile);
          }
          if (params.audioFile) {
            fd.append('audio_file', params.audioFile);
          }
          return fd;
        };

        if (hasFiles) {
          res = await fetch(`${apiBase}/api/audits/run`, {
            method: 'POST',
            headers: authHeaders,
            body: buildFormData(),
          });
        } else {
          res = await fetch(`${apiBase}/api/audits/run`, {
            method: 'POST',
            headers: {
              ...authHeaders,
              'Content-Type': 'application/json',
            },
            body: JSON.stringify({
              dataset_key: params.datasetKey,
              mode: params.mode,
              company_name: params.companyName?.trim() || undefined,
              ticker: params.ticker?.trim() || undefined,
              fiscal_period: params.fiscalPeriod?.trim() || undefined,
            }),
          });

          if (res.status === 415 || res.status === 422) {
            res = await fetch(`${apiBase}/api/audits/run`, {
              method: 'POST',
              headers: authHeaders,
              body: buildFormData(),
            });
          }
        }

        if (!res.ok) {
          const errText = await res.text();
          throw new Error(errText || `Audit run failed with HTTP ${res.status}`);
        }

        const payload = (await res.json()) as Record<string, unknown>;
        if (isAuditReportShape(payload)) {
          setActiveAuditId(payload.audit_id);
          recordCustomReport(payload);
          setLiveStageEvents(payload.pipeline_events || []);
          setSourceMode((prev) => (prev === 'LIVE_FIRESTORE' ? 'LIVE_FIRESTORE' : 'LIVE_REST'));
          setIsRunningAudit(false);
          return true;
        }

        if (isAuditReportShape(payload.report)) {
          const rep = payload.report;
          setActiveAuditId(rep.audit_id);
          recordCustomReport(rep);
          setLiveStageEvents(rep.pipeline_events || []);
          setSourceMode((prev) => (prev === 'LIVE_FIRESTORE' ? 'LIVE_FIRESTORE' : 'LIVE_REST'));
          setIsRunningAudit(false);
          return true;
        }

        const returnedAuditId =
          typeof payload.audit_id === 'string' ? payload.audit_id : '';
        if (returnedAuditId) {
          setActiveAuditId(returnedAuditId);
          void connectAuditSseStream(returnedAuditId, token);
          return true;
        }

        setIsRunningAudit(false);
        return true;
      } catch (err) {
        setPipelineError((err as Error).message || 'Unable to reach MarginCall Orchestrator');
        setIsRunningAudit(false);
        return false;
      }
    },
    [apiBase, connectAuditSseStream, recordCustomReport],
  );

  const submitFeedbackTag = useCallback(
    async (tag: SeededFeedbackTag, cardId: string) => {
      const auditId = activeReport.audit_id;
      const voteKey = `${auditId}:${cardId}:${tag}`;
      if (votedKeys[voteKey]) {
        return;
      }

      setVotedKeys((prev) => ({ ...prev, [voteKey]: true }));
      const currentVal = activeReport.feedback_counts?.[tag] ?? 0;
      setOptimisticFeedback((prev) => ({
        ...prev,
        [auditId]: {
          ...activeReport.feedback_counts,
          ...(prev[auditId] ?? {}),
          [tag]: currentVal + 1,
        },
      }));

      try {
        let token = await getCurrentIdToken();
        if (!token) {
          await signInTerminalGuest();
          token = await getCurrentIdToken();
        }

        if (!auditId.endsWith('-preview')) {
          void writeAuthenticatedFeedbackDoc({ auditId, cardId, tag }).catch(() => undefined);

          const headers: Record<string, string> = {
            'Content-Type': 'application/json',
          };
          if (token) {
            headers.Authorization = `Bearer ${token}`;
          }

          const res = await fetch(
            `${apiBase}/api/audits/${encodeURIComponent(auditId)}/feedback`,
            {
              method: 'POST',
              headers,
              body: JSON.stringify({ tag, card_id: cardId }),
            },
          );

          if (res.ok) {
            const json = (await res.json()) as Record<string, unknown>;
            const serverCounts = json.feedback_counts as Record<string, number> | undefined;
            if (serverCounts && typeof serverCounts === 'object') {
              setOptimisticFeedback((prev) => ({
                ...prev,
                [auditId]: serverCounts,
              }));
            }
          }
        }
      } catch {
        // Preserve optimistic count on transient network hiccup
      }
    },
    [activeReport.audit_id, activeReport.feedback_counts, apiBase, votedKeys],
  );

  useEffect(() => {
    return () => {
      streamAbortRef.current?.abort();
    };
  }, []);

  return {
    selectedDataset,
    selectDataset,
    availableReports,
    selectExistingReport,
    report: activeReport,
    sourceMode,
    isLoadingInitial,
    isRunningAudit,
    pipelineError,
    clearPipelineError: () => setPipelineError(null),
    runLiveAudit,
    submitFeedbackTag,
    votedKeys,
  };
}
