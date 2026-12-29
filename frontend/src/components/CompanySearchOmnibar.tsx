import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Building2, Plus, Search, X } from 'lucide-react';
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
}

interface CompanySearchOmnibarProps {
  activeReportId: string;
  availableReports: AuditReport[];
  onSelectExistingReport: (report: AuditReport) => void;
  onOpenAddCompanyModal: (prefill?: {
    companyName?: string;
    ticker?: string;
    datasetKey?: DatasetKey;
  }) => void;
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
}) => {
  const [query, setQuery] = useState('');
  const [isOpen, setIsOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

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

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (query.trim() && filteredReports.length === 1) {
      onSelectExistingReport(filteredReports[0]);
      setQuery('');
      setIsOpen(false);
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
          placeholder="Search audited companies (HP, Infosys, Fractal…) or type any company / ticker to add…"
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
          className="ev2-omnibar-cta"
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
          {/* If user typed a company query, put "+ Audit <query>" right at the top when no exact match */}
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

          {filteredReports.length > 0 && (
            <div className="ev2-omnibar-group">
              <div className="ev2-omnibar-group-label">
                {query.trim() ? 'Matching Audited Companies' : 'Ready-to-Explore Audited Companies'}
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
