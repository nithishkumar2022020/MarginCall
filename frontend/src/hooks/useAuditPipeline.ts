import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { EDITORIAL_FALLBACK_SHOWCASES } from '../data/editorialFallbackShowcases';
import {
  ensureAuthenticatedIdToken,
  getCurrentIdToken,
  resolveApiBaseUrl,
  subscribeToAuditReport,
  subscribeToShowcaseAudits,
  writeAuthenticatedFeedbackDoc,
} from '../lib/firebase';
import {
  formatDecimalDisplay,
  type AuditReport,
  type DatasetKey,
  type PipelineStageEvent,
  type SeededFeedbackTag,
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
  useLiveSecFeed?: boolean;
}

export interface SecEdgarLookupResult {
  ticker: string;
  cik: string;
  companyName: string;
  form: string;
  filingDate: string;
  reportDate: string;
  fiscalPeriodLabel: string;
  accessionNumber: string;
  secFilingUrl: string;
  revenueSummary: string;
  grossMarginSummary: string;
  operatingIncomeSummary: string;
}

export interface FilingSearchItem {
  item_id: string;
  source: 'VERIFIED_BUNDLE' | 'SEC_EDGAR_LIVE';
  dataset_key: DatasetKey;
  ticker: string;
  company_name: string;
  identifier: string;
  jurisdiction_label: string;
  fiscal_period: string;
  has_pdf: boolean;
  has_audio: boolean;
  pdf_download_url: string;
  pdf_filename: string;
  audio_download_url: string | null;
  audio_filename: string | null;
  external_filing_url: string;
}

function resolveFeedUrl(relativeOrFullUrl: string): string {
  const trimmed = relativeOrFullUrl.trim();
  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }
  const apiBase = resolveApiBaseUrl();
  const normalizedPath = trimmed.startsWith('/') ? trimmed : `/${trimmed}`;
  return `${apiBase}${normalizedPath}`;
}

export async function searchRegulatoryFilings(
  query: string,
  limit = 15,
): Promise<FilingSearchItem[]> {
  const apiBase = resolveApiBaseUrl();
  const res = await fetch(
    `${apiBase}/api/feeds/search?q=${encodeURIComponent(query)}&limit=${limit}`,
    { headers: { Accept: 'application/json' } },
  );

  if (!res.ok) {
    let detail = `Regulatory filing search returned HTTP ${res.status}`;
    try {
      const errBody = (await res.json()) as Record<string, unknown>;
      if (typeof errBody.detail === 'string' && errBody.detail.trim()) {
        detail = errBody.detail.trim();
      }
    } catch {
      // Keep HTTP status fallback
    }
    throw new Error(detail);
  }

  const raw = (await res.json()) as unknown;
  if (Array.isArray(raw)) {
    return raw as FilingSearchItem[];
  }
  if (raw && typeof raw === 'object') {
    const results = (raw as { results?: unknown }).results;
    if (Array.isArray(results)) {
      return results as FilingSearchItem[];
    }
  }
  return [];
}

export async function fetchFilingBlobAsFile(
  relativeOrFullUrl: string,
  filename: string,
  fallbackMime: string,
): Promise<File> {
  const targetUrl = resolveFeedUrl(relativeOrFullUrl);
  const res = await fetch(targetUrl);
  if (!res.ok) {
    throw new Error(`Unable to download ${filename} (HTTP ${res.status})`);
  }
  const blob = await res.blob();
  const headerMime = res.headers.get('content-type')?.split(';')[0]?.trim() || '';
  const resolvedMime =
    blob.type && blob.type !== 'application/octet-stream'
      ? blob.type
      : headerMime && headerMime !== 'application/octet-stream'
        ? headerMime
        : fallbackMime;
  return new File([blob], filename, { type: resolvedMime });
}

function formatEdgarFactValue(rawVal: unknown, rawUnit: unknown): string {
  if (rawVal === null || rawVal === undefined || rawVal === '') {
    return '—';
  }
  const unitStr = typeof rawUnit === 'string' ? rawUnit.trim().toUpperCase() : '';
  const numeric =
    typeof rawVal === 'number'
      ? rawVal
      : typeof rawVal === 'string'
        ? Number.parseFloat(rawVal.replace(/,/g, ''))
        : Number.NaN;

  if (unitStr.includes('PCT') || unitStr.includes('%') || unitStr.includes('PERCENT')) {
    return `${formatDecimalDisplay(String(rawVal))}%`;
  }
  if (Number.isFinite(numeric) && unitStr === 'USD' && Math.abs(numeric) >= 1_000_000) {
    const inMillions = (numeric / 1_000_000).toFixed(2);
    return `$${formatDecimalDisplay(inMillions)}M`;
  }
  if (unitStr.includes('USD_MILLIONS') || unitStr === '$M') {
    return `$${formatDecimalDisplay(String(rawVal))}M`;
  }
  if (unitStr === 'USD') {
    return `$${formatDecimalDisplay(String(rawVal))}`;
  }
  const formatted = formatDecimalDisplay(
    typeof rawVal === 'number' || typeof rawVal === 'string' ? rawVal : String(rawVal),
  );
  return unitStr ? `${formatted} ${unitStr}` : formatted;
}

function extractFactSummary(
  source: Record<string, unknown>,
  candidateKeys: string[],
  defaultUnitHint = 'USD',
): string {
  const containers: unknown[] = [
    source.metrics,
    source.xbrl_metrics,
    source.gaap_metrics,
    source.facts,
    source.xbrl_facts,
    source.derived_margins,
    source,
  ];

  const lowerTargets = candidateKeys.map((k) => k.toLowerCase());

  const formatEntry = (entry: unknown, fallbackUnit: string): string | null => {
    if (entry === null || entry === undefined || entry === '') {
      return null;
    }
    if (typeof entry === 'string' || typeof entry === 'number') {
      return formatEdgarFactValue(entry, fallbackUnit);
    }
    if (typeof entry === 'object') {
      const rec = entry as Record<string, unknown>;
      const val =
        rec.current_value ??
        rec.current_period_value ??
        rec.latest_value ??
        rec.value ??
        rec.current;
      if (val === null || val === undefined || val === '') {
        return null;
      }
      const unit = rec.unit ?? fallbackUnit;
      const unitUpper = String(unit ?? '').trim().toUpperCase();
      const isRateMetric =
        unitUpper.includes('PCT') || unitUpper.includes('%') || unitUpper.includes('BPS');
      const base = formatEdgarFactValue(val, unit);
      const deltaPct = rec.delta_pct ?? rec.pct_delta;
      const deltaBps = rec.delta_bps ?? rec.bps_delta;
      if (isRateMetric && deltaBps !== undefined && deltaBps !== null && String(deltaBps) !== '') {
        const bpsNum = Number(deltaBps);
        const sign = Number.isFinite(bpsNum) && bpsNum > 0 ? '+' : '';
        return `${base} (${sign}${deltaBps} bps)`;
      }
      if (deltaPct !== undefined && deltaPct !== null && String(deltaPct) !== '') {
        const pctNum = Number.parseFloat(String(deltaPct));
        const sign = Number.isFinite(pctNum) && pctNum > 0 ? '+' : '';
        return `${base} (${sign}${deltaPct}%)`;
      }
      if (deltaBps !== undefined && deltaBps !== null && String(deltaBps) !== '') {
        const bpsNum = Number(deltaBps);
        const sign = Number.isFinite(bpsNum) && bpsNum > 0 ? '+' : '';
        return `${base} (${sign}${deltaBps} bps)`;
      }
      return base;
    }
    return null;
  };

  for (const container of containers) {
    if (!container) {
      continue;
    }
    if (Array.isArray(container)) {
      for (const item of container) {
        if (!item || typeof item !== 'object') {
          continue;
        }
        const rec = item as Record<string, unknown>;
        const nameField = String(
          rec.key ?? rec.concept ?? rec.tag ?? rec.metric_name ?? rec.label ?? rec.name ?? '',
        ).toLowerCase();
        if (lowerTargets.some((target) => nameField.includes(target))) {
          const hit = formatEntry(rec, defaultUnitHint);
          if (hit) {
            return hit;
          }
        }
      }
    } else if (typeof container === 'object') {
      const dict = container as Record<string, unknown>;
      for (const key of candidateKeys) {
        if (key in dict) {
          const hit = formatEntry(dict[key], defaultUnitHint);
          if (hit) {
            return hit;
          }
        }
      }
      for (const [k, v] of Object.entries(dict)) {
        const kLower = k.toLowerCase();
        if (lowerTargets.some((target) => kLower === target || kLower.includes(target))) {
          const hit = formatEntry(v, defaultUnitHint);
          if (hit) {
            return hit;
          }
        }
      }
    }
  }
  return 'Disclosed in XBRL';
}

export async function lookupSecEdgarFiling(ticker: string): Promise<SecEdgarLookupResult> {
  const cleanTicker = (ticker || 'HPQ').trim().toUpperCase();
  const apiBase = resolveApiBaseUrl();
  const res = await fetch(
    `${apiBase}/api/feeds/sec-edgar/lookup?ticker=${encodeURIComponent(cleanTicker)}`,
    { headers: { Accept: 'application/json' } },
  );

  if (!res.ok) {
    let detail = `SEC EDGAR lookup returned HTTP ${res.status}`;
    try {
      const errBody = (await res.json()) as Record<string, unknown>;
      if (typeof errBody.detail === 'string' && errBody.detail.trim()) {
        detail = errBody.detail.trim();
      }
    } catch {
      // Keep status message fallback
    }
    throw new Error(detail);
  }

  const raw = (await res.json()) as Record<string, unknown>;
  const filingObj =
    (raw.latest_filing as Record<string, unknown> | undefined) ??
    (raw.filing as Record<string, unknown> | undefined) ??
    (raw.submission as Record<string, unknown> | undefined) ??
    raw;

  const resolvedTicker = String(raw.ticker ?? cleanTicker).trim().toUpperCase();
  const cik = String(
    raw.cik ?? raw.cik10 ?? raw.cik_padded ?? filingObj.cik ?? '',
  ).trim();
  const companyName = String(
    raw.company_name ?? raw.entity_name ?? raw.companyName ?? filingObj.company_name ?? resolvedTicker,
  ).trim();
  const form = String(filingObj.form ?? raw.form ?? '10-Q').trim();
  const filingDate = String(
    filingObj.filing_date ?? raw.filing_date ?? filingObj.filingDate ?? '',
  ).trim();
  const reportDate = String(
    filingObj.report_date ?? raw.report_date ?? filingObj.reportDate ?? '',
  ).trim();
  const accessionNumber = String(
    filingObj.accession_number ?? raw.accession_number ?? filingObj.accessionNumber ?? '',
  ).trim();
  const secFilingUrl = String(
    filingObj.sec_filing_url ??
      raw.sec_filing_url ??
      filingObj.filing_url ??
      raw.filing_url ??
      (cik
        ? `https://www.sec.gov/edgar/browse/?CIK=${encodeURIComponent(cik)}`
        : 'https://www.sec.gov/edgar/searchedgar/companysearch'),
  ).trim();

  const fiscalPeriodLabel = String(
    raw.fiscal_period ??
      filingObj.fiscal_period ??
      `${form} (${reportDate || filingDate || 'Latest Statutory Filing'})`,
  ).trim();

  const revenueSummary = extractFactSummary(
    raw,
    ['Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax', 'SalesRevenueNet', 'revenue'],
    'USD',
  );
  const grossMarginSummary = extractFactSummary(
    raw,
    ['gross_margin_pct', 'gross_margin', 'Gross Margin', 'GrossProfit', 'gross_profit'],
    'PCT',
  );
  const operatingIncomeSummary = extractFactSummary(
    raw,
    ['OperatingIncomeLoss', 'operating_income', 'operating_margin_pct', 'Operating Income'],
    'USD',
  );

  return {
    ticker: resolvedTicker,
    cik,
    companyName,
    form,
    filingDate,
    reportDate,
    fiscalPeriodLabel,
    accessionNumber,
    secFilingUrl,
    revenueSummary,
    grossMarginSummary,
    operatingIncomeSummary,
  };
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
        const token = await ensureAuthenticatedIdToken();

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
          if (params.useLiveSecFeed) {
            fd.append('use_live_sec_feed', 'true');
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
              use_live_sec_feed: params.useLiveSecFeed ? true : undefined,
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
        const token = await ensureAuthenticatedIdToken();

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
