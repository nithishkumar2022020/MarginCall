import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  Building2,
  Download,
  FileText,
  Loader2,
  Paperclip,
  Plus,
  Search,
  Volume2,
  X,
} from 'lucide-react';
import {
  fetchFilingBlobAsFile,
  searchRegulatoryFilings,
  type FilingSearchItem,
} from '../hooks/useAuditPipeline';
import { resolveApiBaseUrl } from '../lib/firebase';
import {
  DATASET_DESCRIPTORS,
  type AuditReport,
  type DatasetKey,
} from '../types/vericall';

export interface PrefilledAddCompanyRequest {
  nonce: number;
  companyName?: string;
  ticker?: string;
  datasetKey?: DatasetKey;
  fiscalPeriod?: string;
  pdfFile?: File | null;
  audioFile?: File | null;
  source?: 'VERIFIED_BUNDLE' | 'SEC_EDGAR_LIVE';
}

interface CompanySearchOmnibarProps {
  activeReportId: string;
  availableReports: AuditReport[];
  onSelectExistingReport: (report: AuditReport) => void;
  onOpenAddCompanyModal: (prefill?: Omit<PrefilledAddCompanyRequest, 'nonce'>) => void;
  onInspectCompanyFiling?: (queryOrTicker: string) => void;
  onAutoAnalyzeCompany?: (queryOrTicker: string) => void;
}

function inferAudioMimeType(filename: string | null | undefined): string {
  const lower = (filename || '').toLowerCase();
  if (lower.endsWith('.wav')) {
    return 'audio/wav';
  }
  if (lower.endsWith('.m4a')) {
    return 'audio/mp4';
  }
  return 'audio/mpeg';
}

function buildDownloadHref(apiBase: string, rawPath: string): string {
  if (/^https?:\/\//i.test(rawPath)) {
    return rawPath;
  }
  return `${apiBase}${rawPath}`;
}

function parseSmartCompanyInput(raw: string): {
  companyName: string;
  ticker: string;
  datasetKey: DatasetKey;
} {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { companyName: '', ticker: '', datasetKey: 'US_10Q' };
  }

  const lower = trimmed.toLowerCase();
  let datasetKey: DatasetKey = 'US_10Q';
  if (/\b(nse|bse|sebi|india|inr|crore|ltd|limited)\b/.test(lower)) {
    datasetKey = 'SEBI_LODR';
  } else if (/\b(ipo|drhp|prospectus|s-1)\b/.test(lower)) {
    datasetKey = 'IPO_DRHP';
  }

  // Handle "Nvidia (NVDA)" or "Apple - AAPL"
  const parenMatch = trimmed.match(/^(.+?)\s*\(([A-Za-z.]{1,10})\)$/);
  if (parenMatch) {
    return {
      companyName: parenMatch[1].trim(),
      ticker: parenMatch[2].trim().toUpperCase(),
      datasetKey,
    };
  }

  // Handle short all-alpha ticker like "NVDA", "AAPL", "TSLA", "TCS"
  if (/^[A-Za-z]{2,5}$/.test(trimmed) && trimmed === trimmed.toUpperCase()) {
    return {
      companyName: '',
      ticker: trimmed.toUpperCase(),
      datasetKey,
    };
  }

  const inferredTicker = trimmed
    .replace(/[^A-Za-z0-9 ]/g, '')
    .split(/\s+/)
    .filter(Boolean)[0]
    ?.slice(0, 5)
    .toUpperCase();

  return {
    companyName: trimmed,
    ticker: inferredTicker || '',
    datasetKey,
  };
}

export const CompanySearchOmnibar: React.FC<CompanySearchOmnibarProps> = ({
  activeReportId,
  availableReports,
  onSelectExistingReport,
  onOpenAddCompanyModal,
  onInspectCompanyFiling,
  onAutoAnalyzeCompany,
}) => {
  const [query, setQuery] = useState('');
  const [isOpen, setIsOpen] = useState(false);
  const [filingItems, setFilingItems] = useState<FilingSearchItem[]>([]);
  const [attachingItemId, setAttachingItemId] = useState<string | null>(null);

  const apiBase = useMemo(() => resolveApiBaseUrl(), []);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const searchSeqRef = useRef<number>(0);

  // Global Cmd+K / Ctrl+K shortcut to jump straight to company search
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        inputRef.current?.focus();
        setIsOpen(true);
      } else if (e.key === 'Escape' && isOpen) {
        setIsOpen(false);
        inputRef.current?.blur();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen]);

  useEffect(() => {
    const onDocMouseDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocMouseDown);
    return () => document.removeEventListener('mousedown', onDocMouseDown);
  }, []);

  // Live regulatory filing & audio directory search directly inside the Omnibar
  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }
    const trimmed = query.trim();
    if (!trimmed) {
      setFilingItems([]);
      return undefined;
    }

    const seq = ++searchSeqRef.current;
    const timer = window.setTimeout(() => {
      void searchRegulatoryFilings(trimmed, 6)
        .then((items) => {
          if (seq === searchSeqRef.current) {
            setFilingItems(items);
          }
        })
        .catch(() => {
          if (seq === searchSeqRef.current) {
            setFilingItems([]);
          }
        });
    }, 120);

    return () => window.clearTimeout(timer);
  }, [isOpen, query]);

  const filteredReports = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) {
      return availableReports;
    }
    return availableReports.filter((rep) => {
      const desc = DATASET_DESCRIPTORS[rep.dataset_key];
      const haystack = [
        rep.company_name,
        rep.ticker,
        rep.fiscal_period,
        rep.dataset_key,
        desc?.filingTitle,
        desc?.pillLabel,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [availableReports, query]);

  const handleLaunchAddWithQuery = () => {
    const parsed = parseSmartCompanyInput(query);
    setIsOpen(false);
    onOpenAddCompanyModal(
      query.trim()
        ? {
            companyName: parsed.companyName,
            ticker: parsed.ticker,
            datasetKey: parsed.datasetKey,
          }
        : undefined,
    );
  };

  const handleAttachFilingItem = async (item: FilingSearchItem) => {
    setAttachingItemId(item.item_id);
    try {
      const pdfPromise =
        item.has_pdf && item.pdf_download_url
          ? fetchFilingBlobAsFile(
              item.pdf_download_url,
              item.pdf_filename || `${item.ticker}_Statutory_Filing.pdf`,
              'application/pdf',
            )
          : Promise.resolve<File | null>(null);

      const audioPromise =
        item.has_audio && item.audio_download_url
          ? fetchFilingBlobAsFile(
              item.audio_download_url,
              item.audio_filename || `${item.ticker}_Earnings_Call.mp3`,
              inferAudioMimeType(item.audio_filename),
            )
          : Promise.resolve<File | null>(null);

      const [pdfFile, audioFile] = await Promise.all([pdfPromise, audioPromise]);
      setIsOpen(false);
      onOpenAddCompanyModal({
        datasetKey: item.dataset_key,
        companyName: item.company_name,
        ticker: item.ticker,
        fiscalPeriod: item.fiscal_period,
        pdfFile,
        audioFile,
        source: item.source,
      });
    } catch {
      setIsOpen(false);
      onOpenAddCompanyModal({
        datasetKey: item.dataset_key,
        companyName: item.company_name,
        ticker: item.ticker,
        fiscalPeriod: item.fiscal_period,
        source: item.source,
      });
    } finally {
      setAttachingItemId(null);
    }
  };

  const scrollToAuditReportSection = () => {
    if (typeof window === 'undefined') return;
    window.requestAnimationFrame(() => {
      const anchor = document.getElementById('audit-report-anchor');
      if (!anchor) return;
      const rect = anchor.getBoundingClientRect();
      const targetTop = Math.max(0, window.scrollY + rect.top - 68);
      window.scrollTo({ top: targetTop, behavior: 'smooth' });
    });
  };

  const handleInspectFilingTarget = (rawTarget: string) => {
    const cleaned = rawTarget.trim();
    if (!cleaned || !onInspectCompanyFiling) return;
    setIsOpen(false);
    setQuery('');
    onInspectCompanyFiling(cleaned);
  };

  const handleAutoAnalyzeTarget = (rawTarget: string) => {
    const cleaned = rawTarget.trim();
    if (!cleaned || !onAutoAnalyzeCompany) return;
    setIsOpen(false);
    setQuery('');
    onAutoAnalyzeCompany(cleaned);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (trimmed && filteredReports.length === 1) {
      onSelectExistingReport(filteredReports[0]);
      setQuery('');
      setIsOpen(false);
      scrollToAuditReportSection();
      return;
    }
    if (trimmed && onInspectCompanyFiling) {
      const preferredTarget = filingItems[0]?.ticker || trimmed;
      handleInspectFilingTarget(preferredTarget);
      return;
    }
    handleLaunchAddWithQuery();
  };

  return (
    <div className="ev2-omnibar-wrap" ref={wrapRef}>
      <form
        className={`ev2-omnibar ${isOpen ? 'is-focused' : ''}`}
        onSubmit={handleSubmit}
        role="search"
        aria-label="Search or add a company earnings call"
      >
        <Search size={15} className="ev2-omnibar-icon" aria-hidden="true" />

        <input
          ref={inputRef}
          type="text"
          data-testid="company-search-input"
          className="ev2-omnibar-input"
          placeholder="Search companies or filings (HP, Infosys, NVDA…) or type any ticker to audit…"
          value={query}
          onFocus={() => setIsOpen(true)}
          onChange={(e) => {
            setQuery(e.target.value);
            if (!isOpen) setIsOpen(true);
          }}
        />

        {query ? (
          <button
            type="button"
            className="ev2-omnibar-clear"
            onClick={() => {
              setQuery('');
              inputRef.current?.focus();
            }}
            aria-label="Clear search query"
          >
            <X size={13} />
          </button>
        ) : (
          <kbd className="ev2-omnibar-kbd tabular-mono" aria-hidden="true">
            ⌘K
          </kbd>
        )}

        <button
          type="button"
          data-testid="omnibar-add-company-btn"
          className={`ev2-omnibar-cta ${query.trim() ? '' : 'is-idle-query'}`}
          onClick={handleLaunchAddWithQuery}
        >
          <Plus size={14} />
          <span>{query.trim() ? `Audit "${query.trim().slice(0, 16)}"` : 'Add Company'}</span>
        </button>
      </form>

      {isOpen && (
        <div
          className="ev2-omnibar-dropdown"
          role="listbox"
          aria-label="Company search suggestions"
          data-testid="company-search-dropdown"
        >
          {/* 1-Click Auto-Download Audio + PDF & Analyze for typed query */}
          {query.trim() && onAutoAnalyzeCompany && (
            <button
              type="button"
              data-testid="omnibar-auto-analyze-query"
              className="ev2-omnibar-add-row"
              onClick={() => handleAutoAnalyzeTarget(query.trim())}
            >
              <div className="ev2-omnibar-add-left">
                <span className="ev2-omnibar-plus-badge">
                  <Download size={13} aria-hidden="true" />
                </span>
                <div>
                  <div style={{ fontWeight: 700, color: 'var(--ink-primary)' }}>
                    Auto-Download Audio + PDF &amp; Analyze &ldquo;{query.trim()}&rdquo;
                  </div>
                  <div style={{ fontSize: '11.5px', color: 'var(--ink-muted)' }}>
                    Fetch latest official filing PDF + call audio clip automatically &amp; run analysis
                  </div>
                </div>
              </div>
              <span className="ev2-omnibar-go">
                Auto-Analyze <ArrowRight size={12} />
              </span>
            </button>
          )}

          {/* If user typed ANY company/ticker, offer 1-click Latest Filing Brief + Audit New Call */}
          {query.trim() && onInspectCompanyFiling && (
            <button
              type="button"
              data-testid="omnibar-inspect-from-query"
              className="ev2-omnibar-add-row"
              onClick={() =>
                handleInspectFilingTarget(filingItems[0]?.ticker || query.trim())
              }
            >
              <div className="ev2-omnibar-add-left">
                <span className="ev2-omnibar-plus-badge">
                  <FileText size={13} />
                </span>
                <div>
                  <div style={{ fontWeight: 600, color: 'var(--ink-primary)' }}>
                    Open Latest Filing &amp; Report News for &ldquo;{query.trim()}&rdquo;
                  </div>
                  <div style={{ fontSize: '11.5px', color: 'var(--ink-muted)' }}>
                    Inspect most recent 10-Q, 10-K, S-1, or SEBI filing metrics &amp; surrounding news
                  </div>
                </div>
              </div>
              <span className="ev2-omnibar-go">
                Latest Filing <ArrowRight size={12} />
              </span>
            </button>
          )}

          {/* If user typed a company query, put "+ Audit <query>" right below */}
          {query.trim() && (
            <button
              type="button"
              data-testid="omnibar-create-from-query"
              className="ev2-omnibar-add-row"
              onClick={handleLaunchAddWithQuery}
            >
              <div className="ev2-omnibar-add-left">
                <span className="ev2-omnibar-plus-badge">
                  <Plus size={13} />
                </span>
                <div>
                  <div style={{ fontWeight: 600, color: 'var(--ink-primary)' }}>
                    Audit &ldquo;{query.trim()}&rdquo; as a New Company Call
                  </div>
                  <div style={{ fontSize: '11.5px', color: 'var(--ink-muted)' }}>
                    Upload their PDF report &amp; call audio — pre-fills company &amp; ticker automatically
                  </div>
                </div>
              </div>
              <span className="ev2-omnibar-go">
                Add &amp; Check <ArrowRight size={12} />
              </span>
            </button>
          )}

          {/* Direct In-Omnibar Regulatory Filing & Call Audio Downloads + 1-Click Attach */}
          {query.trim() && filingItems.length > 0 && (
            <div className="ev2-omnibar-group" style={{ borderBottom: '1px solid var(--border-1)' }}>
              <div className="ev2-omnibar-group-label">
                Official Filings &amp; Call Recordings (Inspect, Download or 1-Click Attach)
              </div>

              {filingItems.map((item) => {
                const isAttaching = attachingItemId === item.item_id;
                const inspectTarget = item.ticker || item.company_name;
                return (
                  <div
                    key={item.item_id}
                    className="ev2-omnibar-filing-row"
                  >
                    <button
                      type="button"
                      className="ev2-omnibar-filing-select"
                      onClick={() => handleInspectFilingTarget(inspectTarget)}
                    >
                      <div className="ev2-omnibar-company">
                        <span>{item.company_name}</span>
                        <span className="ev2-nav-ticker tabular-mono">{item.ticker}</span>
                      </div>
                      <div className="ev2-omnibar-meta tabular-mono">
                        {item.identifier} · {item.jurisdiction_label} · {item.fiscal_period}
                      </div>
                    </button>

                    <div className="ev2-omnibar-filing-actions">
                      {onAutoAnalyzeCompany && (
                        <button
                          type="button"
                          data-testid={`auto-analyze-${item.item_id}`}
                          title="Automatically download PDF + call audio clip and run analysis"
                          className="btn-editorial btn-editorial-primary"
                          style={{ height: '28px', padding: '0 9px', fontSize: '11.5px' }}
                          onClick={() => handleAutoAnalyzeTarget(item.ticker || item.company_name)}
                        >
                          <Download size={11} aria-hidden="true" />
                          <span>Auto-Analyze</span>
                        </button>
                      )}
                      {onInspectCompanyFiling && (
                        <button
                          type="button"
                          data-testid={`inspect-filing-${item.item_id}`}
                          className="btn-editorial"
                          style={{ height: '28px', padding: '0 8px', fontSize: '11.5px' }}
                          onClick={() => handleInspectFilingTarget(inspectTarget)}
                        >
                          <span>Latest Filing</span>
                          <ArrowRight size={11} />
                        </button>
                      )}
                      {item.has_pdf && item.pdf_download_url && (
                        <a
                          data-testid={`download-pdf-${item.item_id}`}
                          href={buildDownloadHref(apiBase, item.pdf_download_url)}
                          download={item.pdf_filename}
                          className="btn-editorial"
                          style={{ height: '28px', padding: '0 8px', fontSize: '11.5px' }}
                        >
                          <FileText size={12} />
                          <span>PDF</span>
                        </a>
                      )}
                      {item.has_audio && item.audio_download_url && (
                        <a
                          data-testid={`download-audio-${item.item_id}`}
                          href={buildDownloadHref(apiBase, item.audio_download_url)}
                          download={item.audio_filename ?? undefined}
                          className="btn-editorial"
                          style={{ height: '28px', padding: '0 8px', fontSize: '11.5px' }}
                        >
                          <Volume2 size={12} />
                          <span>Audio</span>
                        </a>
                      )}
                      <button
                        type="button"
                        data-testid={`attach-item-${item.item_id}`}
                        className="btn-editorial"
                        style={{ height: '28px', padding: '0 9px', fontSize: '11.5px' }}
                        onClick={() => void handleAttachFilingItem(item)}
                        disabled={attachingItemId !== null}
                      >
                        {isAttaching ? <Loader2 size={12} /> : <Paperclip size={12} />}
                        <span>{isAttaching ? 'Attaching…' : 'Attach'}</span>
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {filteredReports.length > 0 && (
            <div className="ev2-omnibar-group">
              <div className="ev2-omnibar-group-label">
                {query.trim() ? 'Matching Audited Companies' : 'Audited Company Reports'}
              </div>

              {filteredReports.map((rep) => {
                const score = Math.round(rep.executive_credibility_index);
                const isCurrent = rep.audit_id === activeReportId;
                const descriptor =
                  DATASET_DESCRIPTORS[rep.dataset_key] ?? DATASET_DESCRIPTORS.US_10Q;
                const scoreTone =
                  score < 55
                    ? 'var(--sev-critical-text)'
                    : score < 75
                      ? 'var(--sev-high-text)'
                      : 'var(--verified-text)';

                return (
                  <button
                    key={rep.audit_id}
                    type="button"
                    role="option"
                    aria-selected={isCurrent}
                    className={`ev2-omnibar-item ${isCurrent ? 'is-current' : ''}`}
                    onClick={() => {
                      onSelectExistingReport(rep);
                      setQuery('');
                      setIsOpen(false);
                      scrollToAuditReportSection();
                    }}
                  >
                    <div className="ev2-omnibar-item-left">
                      <Building2 size={14} style={{ color: 'var(--ink-muted)', flexShrink: 0 }} />
                      <div style={{ minWidth: 0 }}>
                        <div className="ev2-omnibar-company">
                          <span>{rep.company_name}</span>
                          <span className="ev2-nav-ticker tabular-mono">{rep.ticker}</span>
                          {isCurrent && (
                            <span className="ev2-omnibar-viewing">Viewing</span>
                          )}
                        </div>
                        <div className="ev2-omnibar-meta">
                          {rep.fiscal_period} · {descriptor.filingTitle} ·{' '}
                          {(rep.discrepancy_cards || []).length} red flags
                        </div>
                      </div>
                    </div>

                    <div className="ev2-omnibar-score tabular-mono" style={{ color: scoreTone }}>
                      Trust {score}/100
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          {!query.trim() && (
            <button
              type="button"
              className="ev2-omnibar-add-row is-footer"
              onClick={handleLaunchAddWithQuery}
            >
              <div className="ev2-omnibar-add-left">
                <span className="ev2-omnibar-plus-badge">
                  <Plus size={13} />
                </span>
                <div>
                  <div style={{ fontWeight: 600, color: 'var(--ink-primary)' }}>
                    Add Another Company&apos;s Earnings Call
                  </div>
                  <div style={{ fontSize: '11.5px', color: 'var(--ink-muted)' }}>
                    Compare any US 10-Q, India SEBI quarterly, or IPO prospectus against call audio
                  </div>
                </div>
              </div>
              <span className="ev2-omnibar-go">
                Upload Files <ArrowRight size={12} />
              </span>
            </button>
          )}
        </div>
      )}
    </div>
  );
};
