import React, { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, ExternalLink, FileText } from 'lucide-react';
import { resolveAuditMediaUrl } from '../lib/firebase';
import { DATASET_DESCRIPTORS, type AuditReport } from '../types/vericall';

export interface PdfJumpTarget {
  page: number;
  citationLabel?: string;
  nonce: number;
}

interface PdfDeepViewerProps {
  report: AuditReport;
  jumpTarget: PdfJumpTarget;
  onManualPageChange: (page: number) => void;
}

export const PdfDeepViewer: React.FC<PdfDeepViewerProps> = ({
  report,
  jumpTarget,
  onManualPageChange,
}) => {
  const activePage = Math.max(1, jumpTarget.page || 1);
  const [pageInput, setPageInput] = useState<string>(String(activePage));

  useEffect(() => {
    setPageInput(String(activePage));
  }, [activePage]);

  const basePdfUrl = resolveAuditMediaUrl(report.audit_id, report.pdf_url, 'pdf');
  const cleanBaseUrl = basePdfUrl.split('#')[0];
  const pdfSrcWithHash = `${cleanBaseUrl}#page=${activePage}&view=FitH`;

  const descriptor = DATASET_DESCRIPTORS[report.dataset_key] ?? DATASET_DESCRIPTORS.US_10Q;
  const activeCitation =
    jumpTarget.citationLabel || `${descriptor.filingTitle} · Statutory Page ${activePage}`;

  const handlePageInputSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = Number.parseInt(pageInput, 10);
    if (Number.isFinite(parsed) && parsed >= 1) {
      onManualPageChange(parsed);
    }
  };

  return (
    <section className="sheet-panel" aria-label="Statutory Filing Deep PDF Viewer">
      <div className="sheet-panel-header">
        <div>
          <div className="sheet-panel-kicker">
            Synchronized Statutory Document · {descriptor.regulatoryRegime}
          </div>
          <h2 className="sheet-panel-title">
            <FileText
              size={15}
              style={{ display: 'inline', verticalAlign: '-2px', marginRight: '6px' }}
            />
            {descriptor.filingTitle} ({descriptor.currencyHint})
          </h2>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
          <button
            type="button"
            className="btn-editorial tabular-mono"
            onClick={() => onManualPageChange(Math.max(1, activePage - 1))}
            disabled={activePage <= 1}
            aria-label="Previous PDF page"
          >
            <ChevronLeft size={13} />
          </button>

          <form
            onSubmit={handlePageInputSubmit}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '0.28rem' }}
          >
            <span className="tabular-mono" style={{ fontSize: '0.72rem', color: 'var(--text-secondary)' }}>
              p.
            </span>
            <input
              type="number"
              min={1}
              max={999}
              aria-label="Jump to PDF page number"
              data-testid="pdf-page-input"
              className="form-input tabular-mono"
              style={{ width: '54px', padding: '0.24rem 0.38rem', textAlign: 'center', fontSize: '0.75rem' }}
              value={pageInput}
              onChange={(e) => setPageInput(e.target.value)}
            />
          </form>

          <button
            type="button"
            className="btn-editorial tabular-mono"
            onClick={() => onManualPageChange(activePage + 1)}
            aria-label="Next PDF page"
          >
            <ChevronRight size={13} />
          </button>

          <a
            href={pdfSrcWithHash}
            target="_blank"
            rel="noopener noreferrer"
            data-testid="pdf-open-new-tab"
            className="btn-editorial tabular-mono"
            title={`Open statutory PDF at #page=${activePage} in new tab`}
          >
            #page={activePage}
            <ExternalLink size={11} />
          </a>
        </div>
      </div>

      {/* Active Statutory Citation Banner */}
      <div className="pdf-citation-banner" data-testid="pdf-active-citation-banner">
        <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
          Active Citation: <span className="editorial-serif">{activeCitation}</span>
        </span>
        <span className="tabular-mono" style={{ color: 'var(--text-secondary)', fontSize: '0.71rem' }}>
          Anchor: #page={activePage}
        </span>
      </div>

      {/* Embedded Statutory PDF Surface (keyed by audit + page + nonce so Chromium/WebKit reliably jumps to #page=N) */}
      <div className="pdf-frame-wrapper">
        <object
          key={`${report.audit_id}-p${activePage}-n${jumpTarget.nonce}`}
          data={pdfSrcWithHash}
          type="application/pdf"
          className="pdf-iframe"
          aria-label={`Statutory PDF ${report.company_name} page ${activePage}`}
        >
          <iframe
            title={`Statutory Filing PDF — ${report.company_name} (#page=${activePage})`}
            src={pdfSrcWithHash}
            className="pdf-iframe"
          />
        </object>
      </div>
    </section>
  );
};
