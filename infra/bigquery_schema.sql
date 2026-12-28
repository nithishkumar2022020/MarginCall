-- VeriCall Institutional Forensic Audit Warehouse Schema
-- Project: gemini-sprints26hyd-1328 | Location: us-central1

CREATE SCHEMA IF NOT EXISTS `gemini-sprints26hyd-1328.vericall_warehouse`
OPTIONS (
  location = 'us-central1',
  description = 'VeriCall multi-quarter management claims and statutory metrics corpus for semantic narrative drift detection'
);

CREATE TABLE IF NOT EXISTS `gemini-sprints26hyd-1328.vericall_warehouse.quarterly_corpus` (
  doc_id STRING OPTIONS(description = 'Deterministic document/claim identifier'),
  ticker STRING OPTIONS(description = 'Issuer ticker or regulatory symbol'),
  jurisdiction STRING OPTIONS(description = 'Filing regime: US_10Q, SEBI_LODR, or IPO_DRHP'),
  fiscal_period STRING OPTIONS(description = 'Fiscal quarter or restated annual period, e.g. Q1 FY26'),
  metric_category STRING OPTIONS(description = 'Normalized financial metric category'),
  speaker_or_section STRING OPTIONS(description = 'Executive role (CEO/CFO/MD) or statutory filing section'),
  narrative_text STRING OPTIONS(description = 'Verbatim management commentary or filing footnote disclosure'),
  reported_value NUMERIC OPTIONS(description = 'Statutory or claimed numeric figure'),
  unit STRING OPTIONS(description = 'Currency/scale unit, e.g. USD_MILLIONS, INR_CRORES, PCT, BPS'),
  source_page INT64 OPTIONS(description = '1-indexed statutory filing page number when sourced from PDF'),
  embedding ARRAY<FLOAT64> OPTIONS(description = '768-dimensional gemini-embedding-2 vector'),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP() OPTIONS(description = 'Ingestion timestamp (UTC)')
)
CLUSTER BY ticker, jurisdiction
OPTIONS (
  description = 'Historical quarterly earnings call claims and statutory metrics with 768-dim gemini-embedding-2 vectors'
);
