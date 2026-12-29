import React from 'react';
import { Plus, Search } from 'lucide-react';
import {
  CompanySearchOmnibar,
  type PrefilledAddCompanyRequest,
} from './CompanySearchOmnibar';
import type { AuditReport } from '../types/vericall';

export interface WelcomeLandingHeroProps {
  availableReports: AuditReport[];
  onSelectExistingReport: (report: AuditReport) => void;
  onInspectCompanyFiling: (queryOrTicker: string) => void;
  onAutoAnalyzeCompany: (queryOrTicker: string) => void;
  onOpenAddCompanyModal: (
    prefill?: Omit<PrefilledAddCompanyRequest, 'nonce'>,
  ) => void;
  onOpenFilingVault: () => void;
}

const WELCOME_QUICK_INSPECT_TICKERS: ReadonlyArray<{
  ticker: string;
  name: string;
}> = [
  { ticker: 'NVDA', name: 'NVIDIA' },
  { ticker: 'AAPL', name: 'Apple' },
  { ticker: 'MSFT', name: 'Microsoft' },
  { ticker: 'GOOGL', name: 'Alphabet' },
];

const WELCOME_PILLARS: ReadonlyArray<{
  title: string;
  description: string;
}> = [
  {
    title: 'Live Regulatory Grounding',
    description:
      'Direct XBRL & statutory filing ingestion across SEC EDGAR, NSE/BSE Reg 33, and SEBI DRHP.',
  },
  {
    title: 'Zero-Float Decimal Math',
    description:
      'Every margin, basis-point, and growth claim recomputed in an isolated Python Decimal sandbox with SHA-256 receipts.',
  },
  {
    title: 'Timestamped Call & PDF Proof',
    description:
      'Jump straight from spoken executive quotes to exact statement tables, footnotes, and voice copilot Q&A.',
  },
];

function getTimeOfDayGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) {
    return 'Good morning';
  }
  if (hour < 18) {
    return 'Good afternoon';
  }
  return 'Good evening';
}

export const WelcomeLandingHero: React.FC<WelcomeLandingHeroProps> = ({
  availableReports,
  onSelectExistingReport,
  onInspectCompanyFiling,
  onAutoAnalyzeCompany,
  onOpenAddCompanyModal,
  onOpenFilingVault,
}) => {
  const greeting = React.useMemo(() => getTimeOfDayGreeting(), []);

  return (
    <section
      className="ev2-welcome-hero"
      data-testid="welcome-landing-hero"
      aria-label="Welcome to MarginCall"
    >
      <div className="ev2-welcome-top">
        <div className="ev2-welcome-eyebrow">
          <span className="e2-live-dot" aria-hidden="true" />
          <span className="tabular-mono ev2-welcome-kicker">
            {greeting} · Welcome to MarginCall
          </span>
        </div>

        <h2 className="ev2-welcome-headline editorial-serif">
          Verify every spoken earnings claim against the official filing.
        </h2>

        <p className="ev2-welcome-lead">
          Search any public company to pull live SEC EDGAR 10-Q/10-K XBRL facts
          and NSE/BSE disclosures, or upload an earnings call recording and
          statutory PDF for line-by-line math verification.
        </p>

        <div className="ev2-welcome-omnibar-slot">
          <CompanySearchOmnibar
            activeReportId=""
            availableReports={availableReports}
            onSelectExistingReport={onSelectExistingReport}
            onInspectCompanyFiling={onInspectCompanyFiling}
            onAutoAnalyzeCompany={onAutoAnalyzeCompany}
            onOpenAddCompanyModal={onOpenAddCompanyModal}
          />
        </div>

        <div className="ev2-welcome-actions-bar">
          <div className="ev2-welcome-cta-group">
            <button
              type="button"
              data-testid="welcome-add-company-btn"
              className="btn-editorial btn-editorial-primary"
              onClick={() => onOpenAddCompanyModal()}
            >
              <Plus size={14} aria-hidden="true" />
              <span>Add Company Call</span>
            </button>

            <button
              type="button"
              data-testid="welcome-browse-filings-btn"
              className="btn-editorial"
              onClick={onOpenFilingVault}
            >
              <Search size={13} aria-hidden="true" />
              <span>Browse Filing Vault</span>
            </button>
          </div>

          <div
            className="ev2-welcome-inspect-strip"
            role="navigation"
            aria-label="Inspect live SEC filings"
          >
            <span className="ev2-welcome-inspect-label">Inspect live filing:</span>
            {WELCOME_QUICK_INSPECT_TICKERS.map((item) => (
              <button
                key={item.ticker}
                type="button"
                data-testid={`welcome-inspect-${item.ticker}`}
                className="ev2-welcome-chip tabular-mono"
                onClick={() => onInspectCompanyFiling(item.ticker)}
                title={`Inspect ${item.name} (${item.ticker}) latest statutory filing`}
              >
                <span>{item.ticker}</span>
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="ev2-welcome-pillars">
        {WELCOME_PILLARS.map((pillar) => (
          <div key={pillar.title} className="ev2-welcome-pillar">
            <h3 className="ev2-welcome-pillar-title">{pillar.title}</h3>
            <p className="ev2-welcome-pillar-desc">{pillar.description}</p>
          </div>
        ))}
      </div>
    </section>
  );
};
