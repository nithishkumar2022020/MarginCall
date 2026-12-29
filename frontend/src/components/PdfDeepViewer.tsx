import React, { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, ExternalLink } from 'lucide-react';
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
  showFrame?: boolean;
  onRequestOpenPdfTab?: () => void;
}

const MAX_PDF_PAGE = 250;

export const PdfDeepViewer: React.FC<PdfDeepViewerProps> = ({
  report,
  jumpTarget,
  onManualPageChange,
  showFrame = true,
  onRequestOpenPdfTab,
}) => {
  const lowerBoundPage = Math.max(1, jumpTarget.page || 1);
  const activePage = Math.min(MAX_PDF_PAGE, lowerBoundPage);
  const [pageInput, setPageInput] = useState<string>(String(activePage));

  useEffect(() => {
    setPageInput(String(activePage));
  }, [activePage]);

  const basePdfUrl = resolveAuditMediaUrl(report.audit_id, report.pdf_url, 'pdf');
  const cleanBaseUrl = basePdfUrl.split('#')[0];
  const pdfSrcWithHash = `${cleanBaseUrl}#page=${activePage}&view=FitH&navpanes=0`;

  const descriptor = DATASET_DESCRIPTORS[report.dataset_key] ?? DATASET_DESCRIPTORS.US_10Q;
  const activeCitation =
    jumpTarget.citationLabel || `${descriptor.filingTitle} · Page ${activePage}`;

  const handlePageInputSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = Number.parseInt(pageInput, 10);
    if (Number.isFinite(parsed) && parsed >= 1) {
      const clamped = Math.min(MAX_PDF_PAGE, parsed);
      setPageInput(String(clamped));
      onManualPageChange(clamped);
    } else {
      setPageInput(String(activePage));
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column' }}>
      {/* Compact Filing Citation & Page Jump Strip */}
      <div className="pdf-guide-strip" data-testid="pdf-active-citation-banner">
        <div style={{ minWidth: 0 }}>
          <span style={{ color: 'var(--ink-muted)', marginRight: '6px' }}>
            Report Citation:
          </span>
          <strong style={{ color: 'var(--ink-primary)' }}>{activeCitation}</strong>
          <span
            className="tabular-mono"
            style={{ color: 'var(--ink-muted)', fontSize: '11.5px', marginLeft: '6px' }}
          >
            (#page={activePage})
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <button
            type="button"
            className="btn-editorial tabular-mono"
            style={{ height: '26px', padding: '0 7px' }}
            onClick={() => onManualPageChange(Math.max(1, activePage - 1))}
            disabled={activePage <= 1}
            aria-label="Previous PDF page"
          >
            <ChevronLeft size={13} />
          </button>

          <form
            onSubmit={handlePageInputSubmit}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
          >
            <span style={{ fontSize: '11.5px', color: 'var(--ink-muted)' }}>Page</span>
            <input
              type="number"
              min={1}
              max={MAX_PDF_PAGE}
              aria-label="Jump to PDF page number"
              data-testid="pdf-page-input"
              className="form-input tabular-mono"
              style={{
                width: '48px',
                padding: '3px 5px',
                textAlign: 'center',
                fontSize: '12px',
              }}
              value={pageInput}
              onChange={(e) => setPageInput(e.target.value)}
            />
          </form>

          <button
            type="button"
            className="btn-editorial tabular-mono"
            style={{ height: '26px', padding: '0 7px' }}
            onClick={() => onManualPageChange(Math.min(MAX_PDF_PAGE, activePage + 1))}
            disabled={activePage >= MAX_PDF_PAGE}
            aria-label="Next PDF page"
          >
            <ChevronRight size={13} />
          </button>

          {!showFrame && onRequestOpenPdfTab && (
            <button
              type="button"
              className="btn-editorial"
              style={{ height: '26px', padding: '0 9px', fontSize: '11.5px' }}
              onClick={onRequestOpenPdfTab}
            >
              Preview PDF Inline
            </button>
          )}

          <a
            href={pdfSrcWithHash}
            target="_blank"
            rel="noopener noreferrer"
            data-testid="pdf-open-new-tab"
            className="btn-editorial"
            style={{ height: '26px', padding: '0 9px', fontSize: '11.5px' }}
            title={`Open full ${descriptor.filingTitle} at page ${activePage} in a new browser tab`}
          >
            Full PDF
            <ExternalLink size={11} />
          </a>
        </div>
      </div>

      {showFrame && (
        <div className="pdf-frame-wrapper">
          <object
            key={`${report.audit_id}-p${activePage}-n${jumpTarget.nonce}`}
            data={pdfSrcWithHash}
            type="application/pdf"
            className="pdf-iframe"
            aria-label={`Official Filing PDF ${report.company_name} page ${activePage}`}
          >
            <iframe
              title={`Official Filing PDF — ${report.company_name} (Page ${activePage})`}
              src={pdfSrcWithHash}
              className="pdf-iframe"
            />
          </object>
        </div>
      )}
    </div>
  );
};
