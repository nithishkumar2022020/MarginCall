import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  RefreshCw,
} from 'lucide-react';
import { fetchLiveFilingsNewsFeed } from '../hooks/useAuditPipeline';
import type {
  DatasetKey,
  FeedCategoryFilter,
  LiveFeedNewsItem,
} from '../types/vericall';

export interface LiveFilingsFeedLandingProps {
  activeDataset: DatasetKey;
  onInspectCompanyFiling: (queryOrTicker: string) => void;
  onOpenAuditedDataset: (datasetKey: DatasetKey) => void;
}

const QUICK_JUMP_FILING_COMPANIES: ReadonlyArray<{
  ticker: string;
  name: string;
}> = [
  { ticker: 'NVDA', name: 'NVIDIA' },
  { ticker: 'AAPL', name: 'Apple' },
  { ticker: 'MSFT', name: 'Microsoft' },
  { ticker: 'TSLA', name: 'Tesla' },
  { ticker: 'RDDT', name: 'Reddit' },
  { ticker: 'GOOGL', name: 'Alphabet' },
];

const QUICK_JUMP_AUDITED_COMPANIES: ReadonlyArray<{
  ticker: string;
  label: string;
  datasetKey: DatasetKey;
}> = [
  { ticker: 'HPQ', label: 'HPQ · Audited', datasetKey: 'US_10Q' },
  { ticker: 'INFY', label: 'INFY · Audited', datasetKey: 'SEBI_LODR' },
  { ticker: 'FRACTAL', label: 'FRACTAL · Audited', datasetKey: 'IPO_DRHP' },
];

const CATEGORY_TABS: ReadonlyArray<{
  key: FeedCategoryFilter;
  label: string;
}> = [
  { key: 'ALL', label: 'All Filings' },
  { key: 'QUARTERLY', label: 'Quarterly · 10-Q' },
  { key: 'ANNUAL', label: 'Annual · 10-K' },
  { key: 'IPO', label: 'IPO · S-1 / DRHP' },
  { key: 'SURROUNDING_NEWS', label: 'Report News' },
];

const INITIAL_VERIFIED_FEED_ITEMS: LiveFeedNewsItem[] = [
  {
    id: 'verified-feed-nvda-10q',
    category: 'QUARTERLY',
    form_or_tag: 'Form 10-Q',
    ticker: 'NVDA',
    company_name: 'NVIDIA Corp.',
    headline: 'NVIDIA Corp. Files Form 10-Q Detailing Data Center Revenue & Gross Margin Trajectory',
    summary:
      'Quarterly SEC EDGAR XBRL disclosures break down compute & networking segment growth, inventory purchase obligations, and GAAP operating margins.',
    source: 'SEC EDGAR',
    published_at: '2026-11-20',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0001045810',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'NVDA',
  },
  {
    id: 'verified-feed-hpq-10q',
    category: 'QUARTERLY',
    form_or_tag: 'Form 10-Q',
    ticker: 'HPQ',
    company_name: 'HP Inc.',
    headline: 'HP Inc. Submits Q3 FY26 Form 10-Q With Note 12 Supplier Finance Obligations',
    summary:
      'Consolidated US-GAAP statements report Personal Systems and Printing margins alongside working-capital and supplier finance disclosures.',
    source: 'SEC EDGAR',
    published_at: '2026-08-28',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0000047217',
    has_completed_audit: true,
    dataset_key: 'US_10Q',
    inspect_query: 'HPQ',
  },
  {
    id: 'verified-feed-fractal-drhp',
    category: 'IPO',
    form_or_tag: 'Form S-1 / DRHP',
    ticker: 'FRACTAL',
    company_name: 'Fractal Analytics Limited',
    headline: 'Fractal Analytics Limited Files SEBI ICDR Draft Red Herring Prospectus',
    summary:
      'Restated Ind-AS consolidated schedules detail enterprise AI revenue cohorts, trade receivables days, and contingent tax liabilities.',
    source: 'SEBI Filings',
    published_at: '2026-08-19',
    url: 'https://www.sebi.gov.in/',
    has_completed_audit: true,
    dataset_key: 'IPO_DRHP',
    inspect_query: 'FRACTAL',
  },
  {
    id: 'verified-feed-aapl-10k',
    category: 'ANNUAL',
    form_or_tag: 'Form 10-K',
    ticker: 'AAPL',
    company_name: 'Apple Inc.',
    headline: 'Apple Inc. Files Annual Form 10-K Covering Full-Year Products & Services Gross Margin',
    summary:
      'Audited annual statutory report discloses regional net sales, Services margin expansion, R&D investments, and share repurchase commitments.',
    source: 'SEC EDGAR',
    published_at: '2026-11-01',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0000320193',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'AAPL',
  },
  {
    id: 'verified-feed-infy-reg33',
    category: 'QUARTERLY',
    form_or_tag: 'SEBI Reg 33',
    ticker: 'INFY',
    company_name: 'Infosys Limited',
    headline: 'Infosys Limited Releases Q3 FY26 SEBI LODR Reg 33 Consolidated Financial Results',
    summary:
      'Quarterly Ind-AS filing details operating margin bridge, trainee-inclusive utilization metrics, and related-party subsidiary balances.',
    source: 'NSE / SEBI',
    published_at: '2026-10-17',
    url: 'https://www.nseindia.com/',
    has_completed_audit: true,
    dataset_key: 'SEBI_LODR',
    inspect_query: 'INFY',
  },
  {
    id: 'verified-feed-rddt-ipo',
    category: 'IPO',
    form_or_tag: 'Form S-1',
    ticker: 'RDDT',
    company_name: 'Reddit, Inc.',
    headline: 'Reddit, Inc. Registration & Post-IPO Filings Detail Advertising ARPU & Data Licensing',
    summary:
      'Statutory SEC filings disclose daily active unique trends, AI content licensing commitments, and GAAP gross margin expansion.',
    source: 'SEC EDGAR',
    published_at: '2026-10-29',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0001713445',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'RDDT',
  },
  {
    id: 'verified-feed-msft-10q',
    category: 'QUARTERLY',
    form_or_tag: 'Form 10-Q',
    ticker: 'MSFT',
    company_name: 'Microsoft Corp.',
    headline: 'Microsoft Corp. Quarterly Form 10-Q Details Cloud Revenue & Infrastructure Capex',
    summary:
      'SEC quarterly schedules break out Intelligent Cloud operating income, Azure growth, and commercial remaining performance obligations.',
    source: 'SEC EDGAR',
    published_at: '2026-10-30',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0000789019',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'MSFT',
  },
  {
    id: 'verified-feed-googl-news',
    category: 'SURROUNDING_NEWS',
    form_or_tag: 'Earnings Release',
    ticker: 'GOOGL',
    company_name: 'Alphabet Inc.',
    headline: 'Alphabet Inc. Quarterly Earnings Release & Form 10-Q Highlight Cloud Operating Margin',
    summary:
      'Official quarterly earnings release accompanies Form 10-Q tables covering Search, YouTube advertising, and Google Cloud operating profit.',
    source: 'Investor Relations',
    published_at: '2026-10-29',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0001652044',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'GOOGL',
  },
  {
    id: 'verified-feed-tsla-10k',
    category: 'ANNUAL',
    form_or_tag: 'Form 10-K',
    ticker: 'TSLA',
    company_name: 'Tesla, Inc.',
    headline: 'Tesla, Inc. Annual Form 10-K Outlines Automotive Margin & Energy Deployment',
    summary:
      'Full-year SEC filing reports automotive gross margin excluding regulatory credits, energy generation growth, and capital expenditure guidance.',
    source: 'SEC EDGAR',
    published_at: '2026-01-29',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0001318605',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'TSLA',
  },
];

function formatCategoryBadgeText(item: LiveFeedNewsItem): string {
  const tag = (item.form_or_tag || '').trim();
  switch (item.category) {
    case 'QUARTERLY':
      return `QUARTERLY · ${tag || 'Form 10-Q'}`;
    case 'ANNUAL':
      return `ANNUAL · ${tag || 'Form 10-K'}`;
    case 'IPO':
      return `IPO · ${tag || 'Form S-1 / DRHP'}`;
    case 'SURROUNDING_NEWS':
      if (!tag || tag.toUpperCase() === 'REPORT NEWS') {
        return 'REPORT NEWS';
      }
      return `REPORT NEWS · ${tag}`;
    default:
      return tag || 'OFFICIAL FILING';
  }
}

function formatCompactPublishedDate(raw: string): string {
  const trimmed = (raw || '').trim();
  if (!trimmed) {
    return 'Latest';
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
    return trimmed;
  }
  const parsed = Date.parse(trimmed);
  if (!Number.isNaN(parsed)) {
    const d = new Date(parsed);
    const yyyy = d.getUTCFullYear();
    const mm = String(d.getUTCMonth() + 1).padStart(2, '0');
    const dd = String(d.getUTCDate()).padStart(2, '0');
    return `${yyyy}-${mm}-${dd}`;
  }
  return trimmed.length > 16 ? trimmed.slice(0, 16) : trimmed;
}

export const LiveFilingsFeedLanding: React.FC<LiveFilingsFeedLandingProps> = ({
  activeDataset,
  onInspectCompanyFiling,
  onOpenAuditedDataset,
}) => {
  const [activeCategory, setActiveCategory] = useState<FeedCategoryFilter>('ALL');
  const [feedItems, setFeedItems] = useState<LiveFeedNewsItem[]>(INITIAL_VERIFIED_FEED_ITEMS);
  const [countsByCategory, setCountsByCategory] = useState<Record<string, number>>({});
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [isExpanded, setIsExpanded] = useState<boolean>(false);
  const requestSeqRef = useRef<number>(0);

  const loadFeed = useCallback(
    async (category: FeedCategoryFilter, showSpinner: boolean) => {
      const seq = ++requestSeqRef.current;
      if (showSpinner) {
        setIsRefreshing(true);
      }
      try {
        const res = await fetchLiveFilingsNewsFeed(category, '', 24);
        if (seq !== requestSeqRef.current) {
          return;
        }
        if (Array.isArray(res.items) && res.items.length > 0) {
          setFeedItems(res.items);
        } else {
          const fallbackFiltered =
            category === 'ALL'
              ? INITIAL_VERIFIED_FEED_ITEMS
              : INITIAL_VERIFIED_FEED_ITEMS.filter((it) => it.category === category);
          setFeedItems(fallbackFiltered);
        }
        if (res.counts_by_category && typeof res.counts_by_category === 'object') {
          setCountsByCategory(res.counts_by_category);
        }
      } catch {
        if (seq !== requestSeqRef.current) {
          return;
        }
        const fallbackFiltered =
          category === 'ALL'
            ? INITIAL_VERIFIED_FEED_ITEMS
            : INITIAL_VERIFIED_FEED_ITEMS.filter((it) => it.category === category);
        setFeedItems(fallbackFiltered);
      } finally {
        if (seq === requestSeqRef.current && showSpinner) {
          setIsRefreshing(false);
        }
      }
    },
    [],
  );

  useEffect(() => {
    void loadFeed(activeCategory, false);
  }, [activeCategory, loadFeed]);

  const filteredItems = useMemo(() => {
    if (activeCategory === 'ALL') {
      return feedItems;
    }
    const matching = feedItems.filter((item) => item.category === activeCategory);
    if (matching.length > 0) {
      return matching;
    }
    return INITIAL_VERIFIED_FEED_ITEMS.filter((item) => item.category === activeCategory);
  }, [activeCategory, feedItems]);

  const visibleItems = useMemo(
    () => (isExpanded ? filteredItems : filteredItems.slice(0, 6)),
    [filteredItems, isExpanded],
  );

  return (
    <section
      className="ev2-live-feed-hub"
      data-testid="live-filings-feed-hub"
      aria-label="Live Filings and Report Feed"
    >
      {/* Quick-Jump Company Strip right under the Search Omnibar */}
      <div className="ev2-quick-jump-strip" role="navigation" aria-label="Quick-jump companies">
        <span className="ev2-quick-jump-label">Latest Filings:</span>

        {QUICK_JUMP_FILING_COMPANIES.map((company) => (
          <button
            key={company.ticker}
            type="button"
            data-testid={`quick-jump-${company.ticker}`}
            className="ev2-quick-jump-chip tabular-mono"
            onClick={() => onInspectCompanyFiling(company.ticker)}
            title={`Open ${company.name} (${company.ticker}) latest statutory filing & news`}
          >
            <span>{company.ticker}</span>
          </button>
        ))}

        <span className="ev2-quick-jump-sep" aria-hidden="true" />

        {QUICK_JUMP_AUDITED_COMPANIES.map((audited) => {
          const isCurrentAudit = activeDataset === audited.datasetKey;
          return (
            <button
              key={audited.ticker}
              type="button"
              data-testid={`quick-jump-audited-${audited.ticker}`}
              className={`ev2-quick-jump-chip is-audited ${
                isCurrentAudit ? 'is-active-audit' : ''
              }`}
              onClick={() => onOpenAuditedDataset(audited.datasetKey)}
              title={`Jump to ${audited.ticker} verified call-vs-filing audit report`}
            >
              <CheckCircle2 size={11} aria-hidden="true" />
              <span className="tabular-mono">{audited.label}</span>
            </button>
          );
        })}
      </div>

      {/* Live IPO · Quarterly · Annual Filings & Report News Desk */}
      <div className="ev2-live-feed-desk">
        <div className="ev2-live-feed-header">
          <div className="ev2-live-feed-title-wrap">
            <div className="ev2-live-feed-title-row">
              <span className="ev2-feed-live-dot" aria-hidden="true" />
              <h2 className="ev2-live-feed-title">Live Filings &amp; Report Feed</h2>
            </div>
            <p className="ev2-live-feed-subtitle">
              Strictly IPOs · Quarterly (10-Q / Reg 33) · Annual (10-K / 20-F) &amp; Earnings Releases
            </p>
          </div>

          <div className="ev2-live-feed-toolbar">
            <div
              className="ev2-feed-filter-tabs"
              role="tablist"
              aria-label="Filter filings by report category"
            >
              {CATEGORY_TABS.map((tab) => {
                const selected = activeCategory === tab.key;
                const badgeCount = countsByCategory[tab.key];
                return (
                  <button
                    key={tab.key}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    data-testid={`feed-filter-${tab.key}`}
                    className={`ev2-feed-filter-btn ${selected ? 'is-active' : ''}`}
                    onClick={() => {
                      setActiveCategory(tab.key);
                      setIsExpanded(false);
                    }}
                  >
                    <span>{tab.label}</span>
                    {typeof badgeCount === 'number' && badgeCount > 0 && (
                      <span className="ev2-feed-tab-count tabular-mono">{badgeCount}</span>
                    )}
                  </button>
                );
              })}
            </div>

            <div className="ev2-feed-actions">
              <button
                type="button"
                data-testid="feed-refresh-btn"
                className="btn-editorial ev2-feed-tool-btn"
                onClick={() => void loadFeed(activeCategory, true)}
                disabled={isRefreshing}
                aria-label="Refresh live filings feed"
              >
                <RefreshCw
                  size={12}
                  className={isRefreshing ? 'ev2-spin-icon' : undefined}
                  aria-hidden="true"
                />
                <span>Refresh</span>
              </button>

              <button
                type="button"
                data-testid="feed-expand-toggle"
                className="btn-editorial ev2-feed-tool-btn"
                onClick={() => setIsExpanded((prev) => !prev)}
              >
                {isExpanded ? (
                  <>
                    <ChevronUp size={12} aria-hidden="true" />
                    <span>Show Top 6</span>
                  </>
                ) : (
                  <>
                    <ChevronDown size={12} aria-hidden="true" />
                    <span>
                      Show All{filteredItems.length > 6 ? ` (${filteredItems.length})` : ''}
                    </span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>

        {/* Responsive 3-Column Feed Card Grid */}
        <div className="ev2-live-feed-grid">
          {visibleItems.map((item, idx) => {
            const inspectTarget =
              (item.inspect_query || item.ticker || item.company_name || '').trim();
            const badgeText = formatCategoryBadgeText(item);
            const dateText = formatCompactPublishedDate(item.published_at);

            return (
              <article
                key={item.id || `${inspectTarget}-${idx}`}
                data-testid={`live-feed-card-${idx}`}
                className="ev2-feed-card"
              >
                <div className="ev2-feed-card-body">
                  <div className="ev2-feed-card-top">
                    <span className={`ev2-feed-cat-pill cat-${item.category}`}>
                      {badgeText}
                    </span>
                    <span className="ev2-feed-date tabular-mono">{dateText}</span>
                  </div>

                  <div className="ev2-feed-issuer-row">
                    {item.ticker && (
                      <span className="ev2-feed-ticker tabular-mono">{item.ticker}</span>
                    )}
                    <span className="ev2-feed-company">{item.company_name}</span>
                  </div>

                  <h3 className="ev2-feed-headline">
                    <button
                      type="button"
                      className="ev2-feed-headline-btn"
                      onClick={() => {
                        if (inspectTarget) {
                          onInspectCompanyFiling(inspectTarget);
                        }
                      }}
                    >
                      {item.headline}
                    </button>
                  </h3>

                  <p className="ev2-feed-summary">{item.summary}</p>
                </div>

                <div className="ev2-feed-card-footer">
                  <a
                    href={item.url || 'https://www.sec.gov/edgar/searchedgar/companysearch'}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="ev2-feed-source-link"
                    title={`Open external source (${item.source || 'Regulatory Filing'})`}
                  >
                    <span>Source</span>
                    <ArrowUpRight size={11} aria-hidden="true" />
                  </a>

                  <div className="ev2-feed-card-ctas">
                    {item.has_completed_audit && item.dataset_key && (
                      <button
                        type="button"
                        data-testid={`feed-card-open-audit-${idx}`}
                        className="ev2-feed-audit-pill"
                        onClick={() => {
                          if (item.dataset_key) {
                            onOpenAuditedDataset(item.dataset_key);
                          }
                        }}
                      >
                        <span>Open Audit →</span>
                      </button>
                    )}

                    <button
                      type="button"
                      data-testid={`feed-card-inspect-${idx}`}
                      className="ev2-feed-cta-btn"
                      onClick={() => {
                        if (inspectTarget) {
                          onInspectCompanyFiling(inspectTarget);
                        }
                      }}
                    >
                      <span>Latest Filing →</span>
                    </button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
};
