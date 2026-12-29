import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileText,
  RefreshCw,
  Zap,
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
  onAutoAnalyzeCompany?: (queryOrTicker: string) => void;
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
  { key: 'ALL', label: 'All Dispatches' },
  { key: 'QUARTERLY', label: 'Quarterly' },
  { key: 'ANNUAL', label: 'Annual' },
  { key: 'IPO', label: 'IPOs & Prospectuses' },
  { key: 'SURROUNDING_NEWS', label: 'Earnings Desk' },
];

const WIRE_RECENCY_SLOTS: ReadonlyArray<string> = ['18m', '1h', '3h', 'Today'];

const MONTH_NAMES_SHORT: ReadonlyArray<string> = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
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
      'Quarterly SEC EDGAR XBRL disclosures break down compute and networking segment growth, inventory purchase commitments, and GAAP operating margin progression across hyperscale deployments.',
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
      'Consolidated US-GAAP statements report Personal Systems and Printing segment margins alongside working-capital and off-balance-sheet supplier finance disclosures.',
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
    form_or_tag: 'DRHP',
    ticker: 'FRACTAL',
    company_name: 'Fractal Analytics Limited',
    headline: 'Fractal Analytics Limited Files SEBI ICDR Draft Red Herring Prospectus',
    summary:
      'Restated Ind-AS consolidated schedules detail enterprise AI revenue cohorts, trade receivables days, net retention rates, and contingent tax liabilities.',
    source: 'SEBI Filings',
    published_at: '2026-08-19',
    url: 'https://www.sebi.gov.in/',
    has_completed_audit: true,
    dataset_key: 'IPO_DRHP',
    inspect_query: 'FRACTAL',
  },
  {
    id: 'verified-feed-infy-reg33',
    category: 'QUARTERLY',
    form_or_tag: 'Reg 33',
    ticker: 'INFY',
    company_name: 'Infosys Limited',
    headline: 'Infosys Limited Releases Q3 FY26 SEBI LODR Reg 33 Consolidated Financial Results',
    summary:
      'Quarterly Ind-AS filing details operating margin bridge components, trainee-inclusive utilization metrics, and related-party subsidiary balances.',
    source: 'NSE / SEBI',
    published_at: '2026-10-17',
    url: 'https://www.nseindia.com/',
    has_completed_audit: true,
    dataset_key: 'SEBI_LODR',
    inspect_query: 'INFY',
  },
  {
    id: 'verified-feed-aapl-10k',
    category: 'ANNUAL',
    form_or_tag: 'Form 10-K',
    ticker: 'AAPL',
    company_name: 'Apple Inc.',
    headline: 'Apple Inc. Files Annual Form 10-K Covering Full-Year Products & Services Gross Margin',
    summary:
      'Audited annual statutory report discloses regional net sales, Services gross margin expansion, R&D investments, and share repurchase commitments.',
    source: 'SEC EDGAR',
    published_at: '2026-11-01',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0000320193',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'AAPL',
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
    id: 'verified-feed-amzn-10k',
    category: 'ANNUAL',
    form_or_tag: 'Form 10-K',
    ticker: 'AMZN',
    company_name: 'Amazon.com, Inc.',
    headline: 'Amazon.com, Inc. Annual Form 10-K Breaks Out AWS Operating Income & Useful-Life Schedules',
    summary:
      'Full-year SEC filing details North America, International, and AWS segment margins alongside server depreciation schedule assumptions.',
    source: 'SEC EDGAR',
    published_at: '2026-02-06',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0001018724',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'AMZN',
  },
  {
    id: 'verified-feed-ather-drhp',
    category: 'IPO',
    form_or_tag: 'DRHP',
    ticker: 'ATHER',
    company_name: 'Ather Energy Limited',
    headline: 'Ather Energy Limited SEBI DRHP Restated Schedules Detail Unit Economics & R&D Spend',
    summary:
      'Public-issue prospectus sets out restated Ind-AS bill-of-materials cost reductions, charging network capex, and subsidy receivables.',
    source: 'SEBI Filings',
    published_at: '2026-09-09',
    url: 'https://www.sebi.gov.in/',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'ATHER',
  },
  {
    id: 'verified-feed-meta-news',
    category: 'SURROUNDING_NEWS',
    form_or_tag: 'Form 8-K',
    ticker: 'META',
    company_name: 'Meta Platforms, Inc.',
    headline: 'Meta Platforms, Inc. Earnings Release & Form 8-K Update Full-Year Infrastructure Guidance',
    summary:
      'Quarterly results release reconciles Family of Apps operating margin against Reality Labs investments and updated AI data center capex.',
    source: 'Investor Relations',
    published_at: '2026-10-30',
    url: 'https://www.sec.gov/edgar/browse/?CIK=0001326801',
    has_completed_audit: false,
    dataset_key: null,
    inspect_query: 'META',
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

const NEWSROOM_SCOPED_CSS = `
.mc-newsroom-sheet {
  background-color: var(--surface-elevated);
  border: 1px solid var(--border-1);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: var(--card-shadow);
  min-width: 0;
  max-width: 100%;
}

/* 1. Top Breaking Dispatches Wire Masthead Strip */
.mc-wire-masthead {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 16px;
  background-color: var(--surface-2);
  border-bottom: 1px solid var(--border-1);
  min-width: 0;
  max-width: 100%;
}

.mc-wire-anchor {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
  min-width: 0;
}

@keyframes mcWirePulse {
  0%, 100% {
    box-shadow: 0 0 0 2px rgba(220, 38, 38, 0.2);
  }
  50% {
    box-shadow: 0 0 0 4px rgba(220, 38, 38, 0.34);
  }
}

.mc-wire-live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background-color: #dc2626;
  box-shadow: 0 0 0 2px rgba(220, 38, 38, 0.22);
  flex-shrink: 0;
  animation: mcWirePulse 2.8s ease-in-out infinite;
}

.mc-wire-masthead-title {
  margin: 0;
  font-size: 13px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--ink-primary);
  line-height: 1.2;
  white-space: nowrap;
}

.mc-wire-edition-scope {
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 500;
  color: var(--ink-muted);
  padding-left: 8px;
  border-left: 1px solid var(--border-2);
  white-space: nowrap;
}

.mc-wire-ticker-track {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 1 1 auto;
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: none;
  padding: 1px 2px;
}

.mc-wire-ticker-track::-webkit-scrollbar {
  display: none;
}

.mc-wire-ticker-item {
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 5px;
  padding: 4px 8px;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  cursor: pointer;
  white-space: nowrap;
  flex-shrink: 0;
  color: var(--ink-secondary);
  font-size: 11.5px;
  line-height: 1.2;
  transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease;
}

.mc-wire-ticker-item:hover {
  background-color: var(--surface-elevated);
  border-color: var(--border-2);
  color: var(--ink-primary);
}

.mc-wire-ticker-age {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11px;
  color: var(--ink-muted);
}

.mc-wire-ticker-sym {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  color: var(--ink-primary);
}

.mc-wire-ticker-form {
  color: var(--ink-secondary);
  font-weight: 500;
}

.mc-wire-item-sep {
  width: 1px;
  height: 12px;
  background-color: var(--border-1);
  flex-shrink: 0;
}

/* 2. Newsroom Section Edition Bar */
.mc-edition-nav-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  padding: 8px 18px;
  background-color: var(--surface-elevated);
  border-bottom: 1px solid var(--border-1);
  min-width: 0;
  max-width: 100%;
}

.mc-edition-tabs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  min-width: 0;
  max-width: 100%;
}

.mc-edition-tab {
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  color: var(--ink-secondary);
  padding: 5px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 500;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  white-space: nowrap;
  transition: color 150ms ease, background-color 150ms ease, border-color 150ms ease;
}

.mc-edition-tab:hover {
  color: var(--ink-primary);
  background-color: var(--surface-2);
}

.mc-edition-tab.is-active {
  background-color: var(--surface-2);
  border-color: var(--border-2);
  color: var(--ink-primary);
  font-weight: 600;
}

.mc-edition-tab-count {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11px;
  font-weight: 600;
  color: var(--ink-muted);
}

.mc-edition-bar-right {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  margin-left: auto;
}

.mc-edition-desk-note {
  font-size: 11.5px;
  color: var(--ink-muted);
  white-space: nowrap;
}

/* 3. Two-Column Asymmetric Newsroom Grid */
.mc-newsroom-columns {
  display: grid;
  grid-template-columns: minmax(0, 1.38fr) minmax(0, 1fr);
  align-items: stretch;
  min-width: 0;
  max-width: 100%;
}

.mc-editorial-desk-col {
  padding: 20px 22px 22px;
  background-color: var(--surface-elevated);
  border-right: 1px solid var(--border-1);
  display: flex;
  flex-direction: column;
  min-width: 0;
  max-width: 100%;
}

/* Lead Story Spotlight */
.mc-lead-story {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-bottom: 18px;
  min-width: 0;
  max-width: 100%;
}

.mc-story-dateline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  font-size: 12px;
  line-height: 1.35;
  color: var(--ink-muted);
  min-width: 0;
}

.mc-story-outlet {
  font-weight: 600;
  color: var(--ink-secondary);
}

.mc-story-dot {
  color: var(--ink-muted);
}

.mc-story-date {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11.5px;
  color: var(--ink-muted);
}

.mc-ticker-badge {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
  background-color: var(--surface-2);
  border: 1px solid var(--border-2);
  color: var(--ink-primary);
  flex-shrink: 0;
}

.mc-form-tag {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11px;
  font-weight: 500;
  color: var(--ink-secondary);
}

.mc-audited-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 6px;
  border-radius: 4px;
  background-color: var(--verified-bg);
  border: 1px solid var(--verified-border);
  color: var(--verified-text);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.mc-lead-headline {
  margin: 0;
  font-family: var(--font-serif);
  font-size: clamp(20px, 2.1vw, 25px);
  font-weight: 600;
  line-height: 1.24;
  letter-spacing: -0.015em;
  color: var(--ink-primary);
  text-wrap: balance;
  min-width: 0;
}

.mc-headline-trigger {
  appearance: none;
  border: 0;
  background: transparent;
  padding: 0;
  margin: 0;
  font: inherit;
  letter-spacing: inherit;
  line-height: inherit;
  color: inherit;
  text-align: left;
  cursor: pointer;
  overflow-wrap: anywhere;
}

.mc-headline-trigger:hover {
  text-decoration: underline;
  text-decoration-thickness: 1.5px;
  text-underline-offset: 3px;
}

.mc-lead-lede {
  margin: 0;
  font-size: 14px;
  line-height: 1.58;
  color: var(--ink-secondary);
  max-width: 68ch;
  overflow-wrap: anywhere;
}

.mc-lead-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding-top: 4px;
  min-width: 0;
}

.mc-btn-auto-primary {
  appearance: none;
  border: 1px solid var(--ink-primary);
  background-color: var(--ink-primary);
  color: var(--surface-elevated);
  height: 32px;
  padding: 0 12px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  white-space: nowrap;
  transition: opacity 150ms ease, transform 120ms ease;
}

.mc-btn-auto-primary:hover {
  opacity: 0.9;
}

.mc-btn-auto-primary:active {
  transform: scale(0.985);
}

.mc-btn-filing-secondary {
  appearance: none;
  border: 1px solid var(--border-2);
  background-color: var(--surface-2);
  color: var(--ink-primary);
  height: 32px;
  padding: 0 11px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 150ms ease, border-color 150ms ease;
}

.mc-btn-filing-secondary:hover {
  background-color: var(--surface-3);
  border-color: var(--ink-primary);
}

.mc-btn-audit-link {
  appearance: none;
  border: 1px solid var(--verified-border);
  background-color: var(--verified-bg);
  color: var(--verified-text);
  height: 30px;
  padding: 0 10px;
  border-radius: 6px;
  font-size: 11.5px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color 150ms ease;
}

.mc-btn-audit-link:hover {
  border-color: var(--verified-text);
}

.mc-inline-text-action {
  appearance: none;
  border: 0;
  background: transparent;
  padding: 2px 0;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-primary);
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  text-decoration: none;
  white-space: nowrap;
}

.mc-inline-text-action:hover {
  text-decoration: underline;
  text-underline-offset: 2px;
}

.mc-inline-source-link {
  font-size: 12px;
  font-weight: 500;
  color: var(--ink-secondary);
  display: inline-flex;
  align-items: center;
  gap: 3px;
  text-decoration: none;
  white-space: nowrap;
}

.mc-inline-source-link:hover {
  color: var(--ink-primary);
  text-decoration: underline;
  text-underline-offset: 2px;
}

/* Secondary Editorial Stories Stream (Hairline Rules Only, Zero Nested Boxes) */
.mc-secondary-stream {
  display: flex;
  flex-direction: column;
  min-width: 0;
  max-width: 100%;
}

.mc-secondary-story {
  padding: 15px 0;
  border-top: 1px solid var(--border-1);
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
}

.mc-secondary-story:last-child {
  padding-bottom: 0;
}

.mc-secondary-headline {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 17.5px;
  font-weight: 600;
  line-height: 1.32;
  letter-spacing: -0.01em;
  color: var(--ink-primary);
  min-width: 0;
}

.mc-secondary-dek {
  margin: 0;
  font-size: 13.25px;
  line-height: 1.52;
  color: var(--ink-secondary);
  max-width: 66ch;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
}

.mc-secondary-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  padding-top: 2px;
  min-width: 0;
}

.mc-btn-compact-auto {
  appearance: none;
  border: 1px solid var(--border-2);
  background-color: var(--surface-2);
  color: var(--ink-primary);
  height: 26px;
  padding: 0 9px;
  border-radius: 5px;
  font-size: 11.5px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 140ms ease, border-color 140ms ease;
}

.mc-btn-compact-auto:hover {
  background-color: var(--surface-3);
  border-color: var(--ink-primary);
}

/* Right Column: Chronological "Just Hit the Tape" Regulatory Wire */
.mc-wire-tape-col {
  padding: 18px 20px 20px;
  background-color: var(--surface-2);
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
  max-width: 100%;
}

.mc-wire-col-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border-1);
  min-width: 0;
}

.mc-wire-col-heading-group {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}

.mc-wire-col-title {
  margin: 0;
  font-size: 13.5px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--ink-primary);
}

.mc-wire-col-count {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11px;
  font-weight: 500;
  color: var(--ink-muted);
}

.mc-wire-expand-btn {
  appearance: none;
  border: 1px solid var(--border-2);
  background-color: var(--surface-elevated);
  color: var(--ink-primary);
  height: 26px;
  padding: 0 9px;
  border-radius: 5px;
  font-size: 11px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color 140ms ease, background-color 140ms ease;
}

.mc-wire-expand-btn:hover {
  border-color: var(--ink-primary);
}

.mc-wire-timeline {
  position: relative;
  border-left: 1.5px solid var(--border-2);
  margin-left: 5px;
  padding-left: 15px;
  display: flex;
  flex-direction: column;
  gap: 15px;
  min-width: 0;
  max-width: 100%;
}

.mc-wire-entry {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--border-1);
  min-width: 0;
  max-width: 100%;
}

.mc-wire-entry:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}

.mc-wire-node {
  position: absolute;
  left: -19.5px;
  top: 4px;
  width: 7.5px;
  height: 7.5px;
  border-radius: 50%;
  background-color: var(--surface-elevated);
  border: 1.5px solid var(--ink-muted);
}

.mc-wire-node.is-audited {
  border-color: var(--verified-text);
  background-color: var(--verified-bg);
}

.mc-wire-meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px 7px;
  min-width: 0;
}

.mc-wire-time {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11px;
  font-weight: 500;
  color: var(--ink-muted);
  flex-shrink: 0;
}

.mc-wire-form-code {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 10.5px;
  font-weight: 600;
  padding: 1px 5px;
  border-radius: 3px;
  background-color: var(--surface-elevated);
  border: 1px solid var(--border-2);
  color: var(--ink-secondary);
  flex-shrink: 0;
}

.mc-wire-issuer {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-secondary);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mc-wire-issuer-sym {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  color: var(--ink-primary);
  margin-right: 5px;
}

.mc-wire-headline {
  margin: 0;
  font-size: 13.25px;
  font-weight: 600;
  line-height: 1.38;
  color: var(--ink-primary);
  min-width: 0;
}

.mc-wire-headline .mc-headline-trigger {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.mc-wire-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  padding-top: 1px;
  min-width: 0;
}

.mc-wire-mini-btn {
  appearance: none;
  border: 1px solid var(--border-2);
  background-color: var(--surface-elevated);
  color: var(--ink-primary);
  height: 24px;
  padding: 0 8px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color 140ms ease, background-color 140ms ease;
}

.mc-wire-mini-btn:hover {
  border-color: var(--ink-primary);
}

.mc-wire-mini-audit {
  border-color: var(--verified-border);
  background-color: var(--verified-bg);
  color: var(--verified-text);
}

.mc-wire-mini-audit:hover {
  border-color: var(--verified-text);
}

.mc-wire-empty-note {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--ink-secondary);
}

@media (max-width: 1040px) {
  .mc-edition-desk-note,
  .mc-wire-edition-scope {
    display: none;
  }
}

@media (max-width: 880px) {
  .mc-newsroom-columns {
    grid-template-columns: minmax(0, 1fr);
  }

  .mc-editorial-desk-col {
    border-right: 0;
    border-bottom: 1px solid var(--border-1);
    padding: 16px 16px 18px;
  }

  .mc-wire-tape-col {
    padding: 16px;
  }
}

@media (max-width: 560px) {
  .mc-wire-masthead {
    padding: 8px 12px;
    gap: 8px;
  }

  .mc-edition-nav-bar {
    padding: 8px 12px;
  }

  .mc-edition-tabs {
    flex-wrap: nowrap;
    overflow-x: auto;
    scrollbar-width: none;
    max-width: 100%;
    padding-bottom: 2px;
  }

  .mc-edition-tabs::-webkit-scrollbar {
    display: none;
  }

  .mc-editorial-desk-col,
  .mc-wire-tape-col {
    padding: 14px 12px 16px;
  }

  .mc-lead-actions {
    gap: 7px 9px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .mc-wire-live-dot {
    animation: none;
  }
}
`;

function formatDeskOutletName(item: LiveFeedNewsItem): string {
  const raw = (item.source || '').trim();
  const upper = raw.toUpperCase();
  if (!raw || upper === 'SEC EDGAR') {
    return 'SEC EDGAR Desk';
  }
  if (upper.includes('NSE') && upper.includes('SEBI')) {
    return 'NSE & SEBI Desk';
  }
  if (upper.includes('SEBI')) {
    return 'SEBI Filings Desk';
  }
  if (upper === 'INVESTOR RELATIONS') {
    return 'Earnings Desk';
  }
  if (raw === upper && raw.length > 5) {
    return raw
      .toLowerCase()
      .replace(/\b[a-z]/g, (ch) => ch.toUpperCase());
  }
  return raw;
}

function parseDateParts(raw: string): { year: number; monthIdx: number; day: number; iso: string } | null {
  const trimmed = (raw || '').trim();
  if (!trimmed) {
    return null;
  }
  const isoMatch = /^(\d{4})-(\d{2})-(\d{2})/.exec(trimmed);
  if (isoMatch) {
    const year = Number.parseInt(isoMatch[1], 10);
    const monthIdx = Number.parseInt(isoMatch[2], 10) - 1;
    const day = Number.parseInt(isoMatch[3], 10);
    if (monthIdx >= 0 && monthIdx < 12 && day >= 1 && day <= 31) {
      return { year, monthIdx, day, iso: `${isoMatch[1]}-${isoMatch[2]}-${isoMatch[3]}` };
    }
  }
  const parsed = Date.parse(trimmed);
  if (!Number.isNaN(parsed)) {
    const d = new Date(parsed);
    const year = d.getUTCFullYear();
    const monthIdx = d.getUTCMonth();
    const day = d.getUTCDate();
    const mm = String(monthIdx + 1).padStart(2, '0');
    const dd = String(day).padStart(2, '0');
    return { year, monthIdx, day, iso: `${year}-${mm}-${dd}` };
  }
  return null;
}

function formatEditorialDatelineDate(raw: string): { label: string; iso?: string } {
  const parts = parseDateParts(raw);
  if (parts) {
    return {
      label: `Filed ${MONTH_NAMES_SHORT[parts.monthIdx]} ${parts.day}`,
      iso: parts.iso,
    };
  }
  const trimmed = (raw || '').trim();
  return { label: trimmed ? trimmed.slice(0, 16) : 'Latest filing' };
}

function formatWireShortDate(raw: string): { label: string; iso?: string } {
  const parts = parseDateParts(raw);
  if (parts) {
    return {
      label: `${MONTH_NAMES_SHORT[parts.monthIdx]} ${String(parts.day).padStart(2, '0')}`,
      iso: parts.iso,
    };
  }
  const trimmed = (raw || '').trim();
  return { label: trimmed ? trimmed.slice(0, 12) : 'Latest' };
}

function formatEditorialFormLabel(item: LiveFeedNewsItem): string {
  const raw = (item.form_or_tag || '').trim();
  if (!raw) {
    switch (item.category) {
      case 'QUARTERLY':
        return 'Form 10-Q';
      case 'ANNUAL':
        return 'Form 10-K';
      case 'IPO':
        return 'Form S-1';
      default:
        return 'Earnings Release';
    }
  }
  const upper = raw.toUpperCase();
  if (upper === '10-Q' || upper === '10-K' || upper === '20-F' || upper === '6-K' || upper === '8-K' || upper === 'S-1') {
    return `Form ${upper}`;
  }
  if (upper.includes('DRHP')) {
    return item.source?.toUpperCase().includes('SEBI') ? 'SEBI DRHP' : 'Form S-1 / DRHP';
  }
  if (upper.includes('REG 33')) {
    return 'SEBI Reg 33';
  }
  return raw;
}

function formatCompactWireFormCode(item: LiveFeedNewsItem): string {
  const raw = (item.form_or_tag || '').trim();
  const upper = raw.toUpperCase();
  if (upper.includes('10-Q')) return '10-Q';
  if (upper.includes('10-K')) return '10-K';
  if (upper.includes('20-F')) return '20-F';
  if (upper.includes('6-K')) return '6-K';
  if (upper.includes('8-K')) return '8-K';
  if (upper.includes('DRHP')) return 'DRHP';
  if (upper.includes('S-1')) return 'S-1';
  if (upper.includes('F-1')) return 'F-1';
  if (upper.includes('REG 33')) return 'Reg 33';
  if (upper.includes('EARNINGS')) return '8-K';
  if (!raw) {
    if (item.category === 'IPO') return 'S-1';
    if (item.category === 'ANNUAL') return '10-K';
    if (item.category === 'SURROUNDING_NEWS') return '8-K';
    return '10-Q';
  }
  return raw.length > 10 ? raw.slice(0, 10) : raw;
}

export const LiveFilingsFeedLanding: React.FC<LiveFilingsFeedLandingProps> = ({
  activeDataset,
  onInspectCompanyFiling,
  onOpenAuditedDataset,
  onAutoAnalyzeCompany,
}) => {
  const [activeCategory, setActiveCategory] = useState<FeedCategoryFilter>('ALL');
  const [feedItems, setFeedItems] = useState<LiveFeedNewsItem[]>(INITIAL_VERIFIED_FEED_ITEMS);
  const [latestAllItems, setLatestAllItems] = useState<LiveFeedNewsItem[]>(
    INITIAL_VERIFIED_FEED_ITEMS,
  );
  const [countsByCategory, setCountsByCategory] = useState<Record<string, number>>({});
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [isExpanded, setIsExpanded] = useState<boolean>(false);
  const requestSeqRef = useRef<number>(0);

  const loadFeed = useCallback(async (category: FeedCategoryFilter, showSpinner: boolean) => {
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
        if (category === 'ALL') {
          setLatestAllItems(res.items);
        }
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
  }, []);

  useEffect(() => {
    void loadFeed(activeCategory, false);
  }, [activeCategory, loadFeed]);

  const defaultCounts = useMemo(() => {
    const base: Record<string, number> = {
      ALL: INITIAL_VERIFIED_FEED_ITEMS.length,
      QUARTERLY: 0,
      ANNUAL: 0,
      IPO: 0,
      SURROUNDING_NEWS: 0,
    };
    for (const item of INITIAL_VERIFIED_FEED_ITEMS) {
      base[item.category] = (base[item.category] || 0) + 1;
    }
    return base;
  }, []);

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

  const wireRibbonItems = useMemo(() => {
    const preferredTickers = ['NVDA', 'FRACTAL', 'INFY', 'AAPL'];
    const pool = latestAllItems.length > 0 ? latestAllItems : INITIAL_VERIFIED_FEED_ITEMS;
    const picked: LiveFeedNewsItem[] = [];
    const usedIds = new Set<string>();

    for (const sym of preferredTickers) {
      const hit = pool.find(
        (it) => (it.ticker || it.inspect_query || '').toUpperCase() === sym && !usedIds.has(it.id),
      );
      if (hit) {
        picked.push(hit);
        usedIds.add(hit.id);
      }
    }
    for (const item of pool) {
      if (picked.length >= 4) break;
      if (!usedIds.has(item.id)) {
        picked.push(item);
        usedIds.add(item.id);
      }
    }

    return picked.slice(0, 4).map((item, idx) => {
      const sym = (item.ticker || item.inspect_query || item.company_name).trim();
      const shortForm =
        sym.toUpperCase() === 'FRACTAL'
          ? 'DRHP'
          : sym.toUpperCase() === 'INFY'
            ? 'Reg 33'
            : formatEditorialFormLabel(item);
      return {
        id: item.id || `wire-${idx}`,
        ageLabel: WIRE_RECENCY_SLOTS[idx] || 'Today',
        ticker: sym,
        formLabel: shortForm,
        inspectTarget: (item.inspect_query || item.ticker || item.company_name || '').trim(),
      };
    });
  }, [latestAllItems]);

  const visibleItems = useMemo(
    () => (isExpanded ? filteredItems : filteredItems.slice(0, 9)),
    [filteredItems, isExpanded],
  );

  const { leadStory, secondaryStories, wireStories } = useMemo(() => {
    if (visibleItems.length === 0) {
      return {
        leadStory: null,
        secondaryStories: [] as Array<{ item: LiveFeedNewsItem; index: number }>,
        wireStories: [] as Array<{ item: LiveFeedNewsItem; index: number }>,
      };
    }

    const lead = visibleItems[0];
    const rest = visibleItems.slice(1).map((item, offset) => ({
      item,
      index: offset + 1,
    }));

    if (rest.length >= 4) {
      return {
        leadStory: lead,
        secondaryStories: rest.slice(0, 3),
        wireStories: rest.slice(3),
      };
    }

    if (rest.length >= 2) {
      const leftCount = Math.ceil(rest.length / 2);
      return {
        leadStory: lead,
        secondaryStories: rest.slice(0, leftCount),
        wireStories: rest.slice(leftCount),
      };
    }

    return {
      leadStory: lead,
      secondaryStories: [] as Array<{ item: LiveFeedNewsItem; index: number }>,
      wireStories: rest,
    };
  }, [visibleItems]);

  const totalRightWireAvailable = Math.max(0, filteredItems.length - (1 + secondaryStories.length));

  return (
    <section
      className="ev2-live-feed-hub mc-newsroom-edition"
      data-testid="live-filings-feed-hub"
      aria-label="Live Regulatory Filings and Earnings Newsroom"
    >
      <style>{NEWSROOM_SCOPED_CSS}</style>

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

      {/* Unified Financial Newsroom Edition & Live Regulatory Wire Sheet */}
      <div className="mc-newsroom-sheet">
        {/* 1. Top Breaking Dispatches Ticker Ribbon (Live Wire Masthead Strip) */}
        <div className="mc-wire-masthead">
          <div className="mc-wire-anchor">
            <span className="mc-wire-live-dot" aria-hidden="true" />
            <h2 className="mc-wire-masthead-title">Live Dispatches</h2>
            <span className="mc-wire-edition-scope">IPO · 10-Q · 10-K · Reg 33</span>
          </div>

          <div
            className="mc-wire-ticker-track"
            role="navigation"
            aria-label="Breaking filing dispatches"
          >
            {wireRibbonItems.map((wire, idx) => (
              <React.Fragment key={wire.id}>
                {idx > 0 && <span className="mc-wire-item-sep" aria-hidden="true" />}
                <button
                  type="button"
                  data-testid={`wire-dispatch-${idx}`}
                  className="mc-wire-ticker-item"
                  onClick={() => {
                    if (wire.inspectTarget) {
                      onInspectCompanyFiling(wire.inspectTarget);
                    }
                  }}
                  title={`Inspect ${wire.ticker} (${wire.formLabel}) statutory brief`}
                >
                  <span className="mc-wire-ticker-age">{wire.ageLabel}</span>
                  <span aria-hidden="true">·</span>
                  <span className="mc-wire-ticker-sym">{wire.ticker}</span>
                  <span className="mc-wire-ticker-form">{wire.formLabel}</span>
                </button>
              </React.Fragment>
            ))}
          </div>

          <button
            type="button"
            data-testid="feed-refresh-btn"
            className="btn-editorial ev2-feed-tool-btn"
            onClick={() => void loadFeed(activeCategory, true)}
            disabled={isRefreshing}
            aria-label="Refresh live regulatory dispatches"
          >
            <RefreshCw
              size={12}
              className={isRefreshing ? 'ev2-spin-icon' : undefined}
              aria-hidden="true"
            />
            <span>Refresh</span>
          </button>
        </div>

        {/* 2. Newsroom Edition Category Tabs Bar */}
        <div className="mc-edition-nav-bar">
          <div
            className="mc-edition-tabs"
            role="tablist"
            aria-label="Filter filings by report edition"
          >
            {CATEGORY_TABS.map((tab) => {
              const selected = activeCategory === tab.key;
              const rawCount = countsByCategory[tab.key] ?? defaultCounts[tab.key];
              return (
                <button
                  key={tab.key}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  data-testid={`feed-filter-${tab.key}`}
                  className={`mc-edition-tab ${selected ? 'is-active' : ''}`}
                  onClick={() => {
                    setActiveCategory(tab.key);
                    setIsExpanded(false);
                  }}
                >
                  <span>{tab.label}</span>
                  {typeof rawCount === 'number' && rawCount > 0 && (
                    <span className="mc-edition-tab-count">{rawCount}</span>
                  )}
                </button>
              );
            })}
          </div>

          <div className="mc-edition-bar-right">
            <span className="mc-edition-desk-note">
              SEC EDGAR XBRL · SEBI ICDR · NSE Reg 33
            </span>
          </div>
        </div>

        {/* 3. Authentic Two-Column Asymmetric Newsroom Sheet */}
        <div className="ev2-newsroom-split mc-newsroom-columns">
          {/* LEFT COLUMN (~58%): Lead Story Spotlight + Hairline Editorial Stream */}
          <div className="ev2-newsroom-lead-col mc-editorial-desk-col">
            {leadStory && (() => {
              const leadTarget = (
                leadStory.inspect_query ||
                leadStory.ticker ||
                leadStory.company_name ||
                ''
              ).trim();
              const leadOutlet = formatDeskOutletName(leadStory);
              const leadDate = formatEditorialDatelineDate(leadStory.published_at);
              const leadForm = formatEditorialFormLabel(leadStory);

              return (
                <article
                  data-testid="live-feed-card-0"
                  className="mc-lead-story"
                >
                  <div className="mc-story-dateline">
                    <span className="mc-story-outlet">{leadOutlet}</span>
                    <span className="mc-story-dot" aria-hidden="true">·</span>
                    <time className="mc-story-date" dateTime={leadDate.iso}>
                      {leadDate.label}
                    </time>
                    {leadStory.ticker && (
                      <span className="mc-ticker-badge">{leadStory.ticker}</span>
                    )}
                    <span className="mc-form-tag">{leadForm}</span>
                    {leadStory.has_completed_audit && (
                      <span className="mc-audited-tag">
                        <CheckCircle2 size={11} aria-hidden="true" />
                        <span>Call Audited</span>
                      </span>
                    )}
                  </div>

                  <h3 className="mc-lead-headline">
                    <button
                      type="button"
                      className="mc-headline-trigger"
                      onClick={() => {
                        if (leadTarget) {
                          onInspectCompanyFiling(leadTarget);
                        }
                      }}
                    >
                      {leadStory.headline}
                    </button>
                  </h3>

                  <p className="mc-lead-lede">{leadStory.summary}</p>

                  <div className="mc-lead-actions">
                    {onAutoAnalyzeCompany && leadTarget && (
                      <button
                        type="button"
                        data-testid="feed-auto-analyze-0"
                        className="mc-btn-auto-primary"
                        onClick={() => onAutoAnalyzeCompany(leadTarget)}
                        title={`Automatically download ${leadStory.company_name} filing PDF + call audio clip and run forensic cross-examination`}
                      >
                        <Zap size={12} aria-hidden="true" />
                        <span>Auto-Fetch &amp; Analyze</span>
                      </button>
                    )}

                    <button
                      type="button"
                      data-testid="feed-card-inspect-0"
                      className={
                        onAutoAnalyzeCompany ? 'mc-btn-filing-secondary' : 'mc-btn-auto-primary'
                      }
                      onClick={() => {
                        if (leadTarget) {
                          onInspectCompanyFiling(leadTarget);
                        }
                      }}
                    >
                      <FileText size={12} aria-hidden="true" />
                      <span>Read Latest Filing</span>
                    </button>

                    {leadStory.has_completed_audit && leadStory.dataset_key && (
                      <button
                        type="button"
                        data-testid="feed-card-open-audit-0"
                        className="mc-btn-audit-link"
                        onClick={() => {
                          if (leadStory.dataset_key) {
                            onOpenAuditedDataset(leadStory.dataset_key);
                          }
                        }}
                      >
                        <CheckCircle2 size={12} aria-hidden="true" />
                        <span>Open Call Audit</span>
                      </button>
                    )}

                    <a
                      href={
                        leadStory.url || 'https://www.sec.gov/edgar/searchedgar/companysearch'
                      }
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mc-inline-source-link"
                      title={`Open official statutory filing source (${leadOutlet})`}
                    >
                      <span>Original Source</span>
                      <ArrowUpRight size={12} aria-hidden="true" />
                    </a>
                  </div>
                </article>
              );
            })()}

            {secondaryStories.length > 0 && (
              <div className="mc-secondary-stream">
                {secondaryStories.map(({ item, index }) => {
                  const inspectTarget = (
                    item.inspect_query ||
                    item.ticker ||
                    item.company_name ||
                    ''
                  ).trim();
                  const outlet = formatDeskOutletName(item);
                  const dateInfo = formatEditorialDatelineDate(item.published_at);
                  const formLabel = formatEditorialFormLabel(item);

                  return (
                    <article
                      key={item.id || `${inspectTarget}-${index}`}
                      data-testid={`live-feed-card-${index}`}
                      className="mc-secondary-story"
                    >
                      <div className="mc-story-dateline">
                        <span className="mc-story-outlet">{outlet}</span>
                        <span className="mc-story-dot" aria-hidden="true">·</span>
                        <time className="mc-story-date" dateTime={dateInfo.iso}>
                          {dateInfo.label}
                        </time>
                        <span className="mc-story-dot" aria-hidden="true">·</span>
                        <span className="mc-form-tag">{formLabel}</span>
                        {item.ticker && (
                          <span className="mc-ticker-badge">{item.ticker}</span>
                        )}
                        {item.has_completed_audit && (
                          <span className="mc-audited-tag">
                            <CheckCircle2 size={10} aria-hidden="true" />
                            <span>Audited</span>
                          </span>
                        )}
                      </div>

                      <h3 className="mc-secondary-headline">
                        <button
                          type="button"
                          className="mc-headline-trigger"
                          onClick={() => {
                            if (inspectTarget) {
                              onInspectCompanyFiling(inspectTarget);
                            }
                          }}
                        >
                          {item.headline}
                        </button>
                      </h3>

                      <p className="mc-secondary-dek">{item.summary}</p>

                      <div className="mc-secondary-actions">
                        {onAutoAnalyzeCompany && inspectTarget && (
                          <button
                            type="button"
                            data-testid={`feed-auto-analyze-${index}`}
                            className="mc-btn-compact-auto"
                            onClick={() => onAutoAnalyzeCompany(inspectTarget)}
                            title={`Auto-download ${item.company_name} PDF + audio clip and analyze`}
                          >
                            <Zap size={11} aria-hidden="true" />
                            <span>Auto-Analyze</span>
                          </button>
                        )}

                        <button
                          type="button"
                          data-testid={`feed-card-inspect-${index}`}
                          className="mc-inline-text-action"
                          onClick={() => {
                            if (inspectTarget) {
                              onInspectCompanyFiling(inspectTarget);
                            }
                          }}
                        >
                          <span>Latest Filing</span>
                        </button>

                        {item.has_completed_audit && item.dataset_key && (
                          <button
                            type="button"
                            data-testid={`feed-card-open-audit-${index}`}
                            className="mc-btn-audit-link"
                            style={{ height: '26px', padding: '0 8px', fontSize: '11px' }}
                            onClick={() => {
                              if (item.dataset_key) {
                                onOpenAuditedDataset(item.dataset_key);
                              }
                            }}
                          >
                            <span>Open Call Audit</span>
                          </button>
                        )}

                        <a
                          href={item.url || 'https://www.sec.gov/edgar/searchedgar/companysearch'}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="mc-inline-source-link"
                          title={`Open regulatory filing source (${outlet})`}
                        >
                          <span>Source</span>
                          <ArrowUpRight size={11} aria-hidden="true" />
                        </a>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>

          {/* RIGHT COLUMN (~42%): Chronological "Just Hit the Tape" Regulatory Wire */}
          <aside
            className="ev2-newsroom-tape-col mc-wire-tape-col"
            aria-label="Chronological regulatory filing wire"
          >
            <div className="mc-wire-col-header">
              <div className="mc-wire-col-heading-group">
                <h3 className="mc-wire-col-title">Just Hit the Tape</h3>
                <span className="mc-wire-col-count">
                  {totalRightWireAvailable > 0
                    ? `${wireStories.length} of ${totalRightWireAvailable} wire filings`
                    : `${filteredItems.length} edition dispatches`}
                </span>
              </div>

              {filteredItems.length > 6 && (
                <button
                  type="button"
                  data-testid="feed-expand-toggle"
                  className="mc-wire-expand-btn"
                  onClick={() => setIsExpanded((prev) => !prev)}
                >
                  {isExpanded ? (
                    <>
                      <ChevronUp size={12} aria-hidden="true" />
                      <span>Show Compact Edition</span>
                    </>
                  ) : (
                    <>
                      <ChevronDown size={12} aria-hidden="true" />
                      <span>Show More Dispatches ({filteredItems.length})</span>
                    </>
                  )}
                </button>
              )}
            </div>

            {wireStories.length > 0 ? (
              <div className="mc-wire-timeline">
                {wireStories.map(({ item, index }) => {
                  const inspectTarget = (
                    item.inspect_query ||
                    item.ticker ||
                    item.company_name ||
                    ''
                  ).trim();
                  const shortDate = formatWireShortDate(item.published_at);
                  const shortForm = formatCompactWireFormCode(item);

                  return (
                    <article
                      key={item.id || `${inspectTarget}-${index}`}
                      data-testid={`live-feed-card-${index}`}
                      className="mc-wire-entry"
                    >
                      <span
                        className={`mc-wire-node ${item.has_completed_audit ? 'is-audited' : ''}`}
                        aria-hidden="true"
                      />

                      <div className="mc-wire-meta-row">
                        <time className="mc-wire-time" dateTime={shortDate.iso}>
                          {shortDate.label}
                        </time>
                        <span className="mc-wire-form-code">{shortForm}</span>
                        <span className="mc-wire-issuer">
                          {item.ticker && (
                            <span className="mc-wire-issuer-sym">{item.ticker}</span>
                          )}
                          <span>{item.company_name}</span>
                        </span>
                      </div>

                      <h4 className="mc-wire-headline">
                        <button
                          type="button"
                          className="mc-headline-trigger"
                          onClick={() => {
                            if (inspectTarget) {
                              onInspectCompanyFiling(inspectTarget);
                            }
                          }}
                        >
                          {item.headline}
                        </button>
                      </h4>

                      <div className="mc-wire-actions">
                        {onAutoAnalyzeCompany && inspectTarget && (
                          <button
                            type="button"
                            data-testid={`feed-auto-analyze-${index}`}
                            className="mc-wire-mini-btn"
                            onClick={() => onAutoAnalyzeCompany(inspectTarget)}
                            title={`Auto-fetch & analyze ${item.company_name}`}
                          >
                            <Zap size={10} aria-hidden="true" />
                            <span>Analyze</span>
                          </button>
                        )}

                        <button
                          type="button"
                          data-testid={`feed-card-inspect-${index}`}
                          className="mc-wire-mini-btn"
                          onClick={() => {
                            if (inspectTarget) {
                              onInspectCompanyFiling(inspectTarget);
                            }
                          }}
                        >
                          <span>Filing</span>
                        </button>

                        {item.has_completed_audit && item.dataset_key && (
                          <button
                            type="button"
                            data-testid={`feed-card-open-audit-${index}`}
                            className="mc-wire-mini-btn mc-wire-mini-audit"
                            onClick={() => {
                              if (item.dataset_key) {
                                onOpenAuditedDataset(item.dataset_key);
                              }
                            }}
                          >
                            <span>Audit</span>
                          </button>
                        )}

                        <a
                          href={item.url || 'https://www.sec.gov/edgar/searchedgar/companysearch'}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="mc-inline-source-link"
                          style={{ fontSize: '11.5px' }}
                          title={`Open official filing (${item.source || 'Regulatory Archive'})`}
                        >
                          <span>Source</span>
                          <ArrowUpRight size={11} aria-hidden="true" />
                        </a>
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <p className="mc-wire-empty-note">
                All active dispatches for this edition are highlighted in the lead column. Switch to{' '}
                <button
                  type="button"
                  className="mc-inline-text-action"
                  onClick={() => {
                    setActiveCategory('ALL');
                    setIsExpanded(false);
                  }}
                >
                  All Dispatches
                </button>{' '}
                to monitor the full cross-market regulatory tape.
              </p>
            )}
          </aside>
        </div>
      </div>
    </section>
  );
};
