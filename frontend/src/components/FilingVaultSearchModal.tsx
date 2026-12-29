import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Download,
  ExternalLink,
  FileText,
  Loader2,
  Paperclip,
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
import type { DatasetKey } from '../types/vericall';

export interface FilingAttachmentSelection {
  datasetKey: DatasetKey;
  companyName: string;
  ticker: string;
  fiscalPeriod: string;
  pdfFile: File | null;
  audioFile: File | null;
  source?: 'VERIFIED_BUNDLE' | 'SEC_EDGAR_LIVE';
}

interface FilingVaultSearchModalProps {
  isOpen: boolean;
  onClose: () => void;
  onAttachSelection: (selection: FilingAttachmentSelection) => void;
}

type VaultFilterTab = 'ALL' | 'BUNDLE_AUDIO' | 'SEC_LIVE';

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

export const FilingVaultSearchModal: React.FC<FilingVaultSearchModalProps> = ({
  isOpen,
  onClose,
  onAttachSelection,
}) => {
  const [query, setQuery] = useState<string>('');
  const [activeFilter, setActiveFilter] = useState<VaultFilterTab>('ALL');
  const [results, setResults] = useState<FilingSearchItem[]>([]);
  const [isSearching, setIsSearching] = useState<boolean>(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [attachingItemId, setAttachingItemId] = useState<string | null>(null);
  const [attachError, setAttachError] = useState<string | null>(null);

  const apiBase = useMemo(() => resolveApiBaseUrl(), []);
  const requestSeqRef = useRef<number>(0);
  const initialFetchDoneRef = useRef<boolean>(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!isOpen) {
      initialFetchDoneRef.current = false;
      setAttachError(null);
      setAttachingItemId(null);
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

  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }

    const executeSearch = async (q: string) => {
      const seq = ++requestSeqRef.current;
      setIsSearching(true);
      setSearchError(null);
      try {
        const items = await searchRegulatoryFilings(q, 15);
        if (seq === requestSeqRef.current) {
          setResults(items);
        }
      } catch (err) {
        if (seq === requestSeqRef.current) {
          setSearchError(
            (err as Error).message || 'Unable to query regulatory filing directory.',
          );
        }
      } finally {
        if (seq === requestSeqRef.current) {
          setIsSearching(false);
        }
      }
    };

    if (!initialFetchDoneRef.current && query === '') {
      initialFetchDoneRef.current = true;
      void executeSearch('');
      return undefined;
    }

    const timer = window.setTimeout(() => {
      void executeSearch(query.trim());
    }, 180);

    return () => window.clearTimeout(timer);
  }, [isOpen, query]);

  useEffect(() => {
    if (isOpen) {
      const id = window.setTimeout(() => {
        inputRef.current?.focus();
      }, 20);
      return () => window.clearTimeout(id);
    }
    return undefined;
  }, [isOpen]);

  const filteredResults = useMemo(() => {
    if (activeFilter === 'BUNDLE_AUDIO') {
      return results.filter((item) => item.has_audio);
    }
    if (activeFilter === 'SEC_LIVE') {
      return results.filter((item) => item.source === 'SEC_EDGAR_LIVE');
    }
    return results;
  }, [activeFilter, results]);

  const handleAttachItem = async (item: FilingSearchItem) => {
    setAttachingItemId(item.item_id);
    setAttachError(null);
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

      onAttachSelection({
        datasetKey: item.dataset_key,
        companyName: item.company_name,
        ticker: item.ticker,
        fiscalPeriod: item.fiscal_period,
        pdfFile,
        audioFile,
        source: item.source,
      });
    } catch (err) {
      setAttachError(
        (err as Error).message || 'Unable to download and attach filing files.',
      );
    } finally {
      setAttachingItemId(null);
    }
  };

  if (!isOpen) {
    return null;
  }

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="filing-vault-modal-title"
      data-testid="filing-vault-search-modal"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
    >
      <div className="modal-sheet filing-vault-modal-sheet">
        <div className="sheet-panel-header">
          <div style={{ minWidth: 0 }}>
            <div className="sheet-panel-kicker">
              Statutory Filing &amp; Call Recording Directory
            </div>
            <h2 id="filing-vault-modal-title" className="sheet-panel-title">
              Search, Download, or Attach Official Filings &amp; Call Audio
            </h2>
          </div>
          <button
            type="button"
            className="btn-editorial btn-quiet"
            onClick={onClose}
            aria-label="Close filing search modal"
          >
            <X size={15} />
          </button>
        </div>

        <div className="sheet-panel-body filing-vault-body">
          <div className="filing-vault-toolbar">
            <div className="filing-vault-search-box">
              <Search size={14} className="filing-vault-search-icon" aria-hidden="true" />
              <input
                ref={inputRef}
                type="search"
                data-testid="filing-vault-search-input"
                aria-label="Search company name, ticker, CIK, or CIN"
                className="form-input filing-vault-search-input"
                placeholder="Search company, ticker, CIK, or CIN (e.g. HPQ, Infosys, NVDA, Fractal)…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              {isSearching && (
                <Loader2
                  size={14}
                  className="filing-vault-spinner"
                  aria-label="Searching filings"
                />
              )}
            </div>

            <div
              className="filing-vault-filter-tabs"
              role="tablist"
              aria-label="Filing directory filter"
            >
              <button
                type="button"
                role="tab"
                aria-selected={activeFilter === 'ALL'}
                data-testid="filing-filter-all"
                className={`btn-editorial ${activeFilter === 'ALL' ? 'btn-editorial-primary' : ''}`}
                onClick={() => setActiveFilter('ALL')}
              >
                All Issuers
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeFilter === 'BUNDLE_AUDIO'}
                data-testid="filing-filter-audio"
                className={`btn-editorial ${activeFilter === 'BUNDLE_AUDIO' ? 'btn-editorial-primary' : ''}`}
                onClick={() => setActiveFilter('BUNDLE_AUDIO')}
              >
                Filing + Call Audio
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeFilter === 'SEC_LIVE'}
                data-testid="filing-filter-sec"
                className={`btn-editorial ${activeFilter === 'SEC_LIVE' ? 'btn-editorial-primary' : ''}`}
                onClick={() => setActiveFilter('SEC_LIVE')}
              >
                Live SEC EDGAR
              </button>
            </div>
          </div>

          {(searchError || attachError) && (
            <div role="alert" className="filing-vault-alert">
              {attachError || searchError}
            </div>
          )}

          <div className="filing-vault-results">
            {!isSearching && filteredResults.length === 0 && !searchError && (
              <div className="filing-vault-empty">
                No matching issuers found for{' '}
                <strong className="tabular-mono">{query.trim() || 'current filter'}</strong>.
                Try another ticker or company name.
              </div>
            )}

            {filteredResults.map((item) => {
              const isAttaching = attachingItemId === item.item_id;
              const isBundleWithAudio = item.has_audio;
              const externalLabel = item.external_filing_url?.includes('sec.gov')
                ? 'SEC.gov'
                : 'Registry';

              return (
                <article
                  key={item.item_id}
                  data-testid={`filing-search-item-${item.item_id}`}
                  className="filing-vault-card"
                >
                  <div className="filing-vault-card-top">
                    <div className="filing-vault-identity">
                      <span className="filing-ticker-pill tabular-mono">{item.ticker}</span>
                      <strong className="filing-company-title">{item.company_name}</strong>
                    </div>

                    <span
                      className={`filing-source-badge ${isBundleWithAudio ? 'is-bundle' : 'is-sec-live'}`}
                    >
                      {isBundleWithAudio ? 'PDF + Call Audio' : 'Live SEC EDGAR XBRL'}
                    </span>
                  </div>

                  <div className="filing-vault-meta">
                    <span className="tabular-mono">{item.identifier}</span>
                    <span aria-hidden="true">·</span>
                    <span>{item.jurisdiction_label}</span>
                    <span aria-hidden="true">·</span>
                    <span className="tabular-mono">{item.fiscal_period}</span>
                  </div>

                  <div className="filing-vault-actions">
                    {item.has_pdf && item.pdf_download_url && (
                      <a
                        data-testid={`download-pdf-${item.item_id}`}
                        href={buildDownloadHref(apiBase, item.pdf_download_url)}
                        download={item.pdf_filename}
                        className="btn-editorial"
                      >
                        <FileText size={13} />
                        <span>Download PDF</span>
                      </a>
                    )}

                    {item.has_audio && item.audio_download_url && (
                      <a
                        data-testid={`download-audio-${item.item_id}`}
                        href={buildDownloadHref(apiBase, item.audio_download_url)}
                        download={item.audio_filename ?? undefined}
                        className="btn-editorial"
                      >
                        <Volume2 size={13} />
                        <span>Download Audio</span>
                      </a>
                    )}

                    {item.external_filing_url && (
                      <a
                        data-testid={`external-filing-${item.item_id}`}
                        href={item.external_filing_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="btn-editorial btn-quiet"
                      >
                        <span>{externalLabel}</span>
                        <ExternalLink size={12} />
                      </a>
                    )}

                    <button
                      type="button"
                      data-testid={`attach-item-${item.item_id}`}
                      className="btn-editorial btn-editorial-primary filing-attach-btn"
                      onClick={() => void handleAttachItem(item)}
                      disabled={attachingItemId !== null}
                    >
                      {isAttaching ? <Loader2 size={13} /> : <Paperclip size={13} />}
                      <span>{isAttaching ? 'Attaching…' : 'Attach to Audit'}</span>
                    </button>
                  </div>
                </article>
              );
            })}
          </div>

          <div className="filing-vault-footer">
            <span>
              <Download size={12} style={{ verticalAlign: 'text-bottom', marginRight: 4 }} />
              Download files directly to your machine or click <strong>Attach to Audit</strong>{' '}
              to load them into the audit runner.
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
