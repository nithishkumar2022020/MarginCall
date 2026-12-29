/**
 * Strict TypeScript mirror of `vericall_shared/schemas.py`.
 * Decimal fields serialized by Pydantic v2 are typed as `string | number`
 * to preserve exact arbitrary-precision decimal strings in institutional audit displays.
 */

export type DecimalValue = string | number;

export type DatasetKey = 'US_10Q' | 'SEBI_LODR' | 'IPO_DRHP';

export type SeverityLevel = 'CRITICAL' | 'HIGH' | 'MEDIUM';

export type DensityMode = 'comfortable' | 'compact';

export type AcousticMarker =
  | 'pitch_shift'
  | 'hesitation_cluster'
  | 'evasive_pivot'
  | 'qualifier_stacking';

export type ComparisonBasis = 'QoQ' | 'YoY' | 'TTM' | 'Restated_DRHP';

export type AccountingStandard = 'US-GAAP' | 'Non-GAAP' | 'Ind-AS' | 'IFRS';

export type DriftClassification =
  | 'GUIDANCE_WALKBACK'
  | 'REPEATED_ONE_OFF'
  | 'KPI_DEFINITION_SHIFT'
  | 'CONSISTENT';

export type DiscrepancyCategory =
  | 'MARGIN_BRIDGE_SPIN'
  | 'WORKING_CAPITAL_STRESS'
  | 'REPEATED_ONE_OFF_DRIFT'
  | 'FOOTNOTE_OMISSION'
  | 'GUIDANCE_WALKBACK'
  | 'RESTATEMENT_GAP';

export type PipelineStageName =
  | 'SECURITY_SCREEN'
  | 'FANOUT_EXTRACTION'
  | 'EXTRACTION_BARRIER'
  | 'A2A_MATH_SANDBOX'
  | 'FORENSIC_SYNTHESIS'
  | 'CRITIC_AUDIT'
  | 'SEALED';

export type PipelineStageStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'COMPLETED'
  | 'RETRYING'
  | 'FAILED';

export type ModelArmorStatus = 'CLEAN' | 'SANITIZED' | 'BLOCKED';

export interface AudioClaim {
  claim_id: string;
  speaker_role: string;
  verbatim_quote: string;
  timestamp_mm_ss: string;
  audio_timestamp_sec: number;
  audio_end_sec: number;
  vocal_hedging_score: number;
  acoustic_markers: AcousticMarker[];
  metric_target: string;
  claimed_value_raw: string;
  comparison_basis: ComparisonBasis;
}

export interface AudioExtractionResult {
  claims: AudioClaim[];
  overall_hedging_index: number;
  call_duration_sec: number;
}

export interface FilingMetric {
  metric_id: string;
  metric_name: string;
  statement_or_table: string;
  page_number: number;
  current_period_value: DecimalValue;
  prior_period_value: DecimalValue;
  comparison_basis: ComparisonBasis;
  unit: string;
  accounting_standard: AccountingStandard;
  footnote_ref?: string | null;
  footnote_disclosure_risk?: string | null;
}

export interface FilingExtractionResult {
  company_name: string;
  ticker: string;
  jurisdiction: DatasetKey;
  fiscal_period: string;
  metrics: FilingMetric[];
}

export interface HistoricalClaimMatch {
  prior_period: string;
  speaker_or_section: string;
  prior_quote: string;
  prior_reported_value?: number | null;
  unit?: string | null;
  cosine_similarity: number;
  drift_classification: DriftClassification;
}

export interface HistoricalDriftResult {
  matches: HistoricalClaimMatch[];
  narrative_drift_summary: string;
}

export interface MathVerificationPairInput {
  pair_id: string;
  claim_id: string;
  metric_id: string;
  metric_name: string;
  executive_claim_text: string;
  page_number?: number | null;
  claimed_numeric?: DecimalValue | null;
  current_period_value: DecimalValue;
  prior_period_value: DecimalValue;
  unit: string;
  accounting_standard: string;
  ancillary_inputs: Record<string, DecimalValue>;
}

export interface MathVerificationBatchInput {
  audit_id: string;
  pairs: MathVerificationPairInput[];
}

export interface VerifiedMath {
  pair_id: string;
  claim_id: string;
  metric_id: string;
  metric_name: string;
  computed_pct_delta: DecimalValue;
  computed_bps_delta: number;
  forensic_ratios: Record<string, string>;
  discrepancy_detected: boolean;
  materiality_summary: string;
  python_code_executed: string;
  sandbox_stdout: string;
  sha256_proof_hash: string;
}

export interface VerifiedMathBatch {
  results: VerifiedMath[];
  verifier_service_identity: string;
}

export interface CriticCardCheck {
  card_id: string;
  quote_verified: boolean;
  page_verified: boolean;
  unit_parity_verified: boolean;
  math_hash_verified: boolean;
  materiality_threshold_met: boolean;
  rejection_reason?: string | null;
}

export interface CriticAuditVerdict {
  approved: boolean;
  iteration: number;
  checks: CriticCardCheck[];
  rejected_card_ids: string[];
  refinement_directives: string;
}

export interface PipelineStageEvent {
  stage: PipelineStageName;
  status: PipelineStageStatus;
  detail: string;
  timestamp_iso: string;
  critic_pass: number;
}

export interface DiscrepancyCard {
  card_id: string;
  severity: SeverityLevel;
  category: DiscrepancyCategory;
  headline: string;
  metric_name: string;
  audio_claim: AudioClaim;
  filing_reality: FilingMetric;
  verified_math: VerifiedMath;
  historical_drift: HistoricalClaimMatch[];
  forensic_analysis: string;
}

export interface VerifiedClaimProof {
  card_id: string;
  headline: string;
  metric_name: string;
  audio_claim: AudioClaim;
  filing_reality: FilingMetric;
  verified_math: VerifiedMath;
  historical_drift: HistoricalClaimMatch[];
  forensic_analysis: string;
}

export interface AuditReport {
  audit_id: string;
  owner_uid: string;
  is_showcase: boolean;
  dataset_key: DatasetKey;
  company_name: string;
  ticker: string;
  fiscal_period: string;
  executive_credibility_index: number;
  executive_summary: string;
  audio_url: string;
  pdf_url: string;
  discrepancy_cards: DiscrepancyCard[];
  verified_proofs?: VerifiedClaimProof[];
  all_audio_claims: AudioClaim[];
  pipeline_events: PipelineStageEvent[];
  critic_passes_completed: number;
  model_armor_status: ModelArmorStatus;
  cloud_trace_id: string;
  cloud_trace_url: string;
  feedback_counts: Record<string, number>;
  created_at_iso: string;
}

export interface InFlightAuditTarget {
  companyName: string;
  ticker: string;
  fiscalPeriod: string;
  datasetKey: DatasetKey;
  mode: 'fast' | 'thorough';
  startedAtMs: number;
}

export const FEEDBACK_TAGS_SEEDED = [
  'Sharpest Density',
  'Clearer Audio Cue',
  'Better Math Proof',
] as const;

export type SeededFeedbackTag = (typeof FEEDBACK_TAGS_SEEDED)[number];

export interface DatasetDescriptor {
  key: DatasetKey;
  pillLabel: string;
  regulatoryRegime: string;
  filingTitle: string;
  currencyHint: string;
}

export const DATASET_DESCRIPTORS: Record<DatasetKey, DatasetDescriptor> = {
  US_10Q: {
    key: 'US_10Q',
    pillLabel: 'US 10-Q',
    regulatoryRegime: 'SEC EDGAR · US-GAAP',
    filingTitle: 'Form 10-Q',
    currencyHint: '$ in Millions',
  },
  SEBI_LODR: {
    key: 'SEBI_LODR',
    pillLabel: 'SEBI LODR',
    regulatoryRegime: 'SEBI Reg 33 · Ind-AS',
    filingTitle: 'SEBI LODR Clause 41',
    currencyHint: '₹ in Crores',
  },
  IPO_DRHP: {
    key: 'IPO_DRHP',
    pillLabel: 'IPO DRHP',
    regulatoryRegime: 'SEBI ICDR · Restated',
    filingTitle: 'DRHP Restated Financials',
    currencyHint: '₹ in Crores',
  },
};

export const PIPELINE_STAGE_META: Array<{
  stage: PipelineStageName;
  shortTitle: string;
  subtitle: string;
}> = [
  {
    stage: 'SECURITY_SCREEN',
    shortTitle: 'SECURITY_SCREEN',
    subtitle: 'Model Armor & Cloud SDP',
  },
  {
    stage: 'FANOUT_EXTRACTION',
    shortTitle: 'FANOUT_EXTRACTION',
    subtitle: '3x Gemini 4 Neon',
  },
  {
    stage: 'EXTRACTION_BARRIER',
    shortTitle: 'EXTRACTION_BARRIER',
    subtitle: 'ADK JoinNode Sync',
  },
  {
    stage: 'A2A_MATH_SANDBOX',
    shortTitle: 'A2A_MATH_SANDBOX',
    subtitle: 'Private Cloud Run OIDC',
  },
  {
    stage: 'FORENSIC_SYNTHESIS',
    shortTitle: 'FORENSIC_SYNTHESIS',
    subtitle: 'Gemini 4 Carbon Draft',
  },
  {
    stage: 'CRITIC_AUDIT',
    shortTitle: 'CRITIC_AUDIT',
    subtitle: 'Bounded Compliance Loop',
  },
  {
    stage: 'SEALED',
    shortTitle: 'SEALED',
    subtitle: 'SHA-256 Ledger Sealed',
  },
];

export function toDecimalNumber(value: DecimalValue | null | undefined): number {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : 0;
  }
  if (typeof value === 'string') {
    const cleaned = value.replace(/,/g, '').trim();
    const parsed = Number.parseFloat(cleaned);
    return Number.isFinite(parsed) ? parsed : 0;
  }
  return 0;
}

export function formatDecimalDisplay(value: DecimalValue | null | undefined): string {
  if (value === null || value === undefined || value === '') {
    return '—';
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    const num = Number.parseFloat(trimmed);
    if (Number.isFinite(num)) {
      const decimals = trimmed.includes('.') ? Math.min(trimmed.split('.')[1].length, 2) : 0;
      return num.toLocaleString('en-US', {
        minimumFractionDigits: decimals,
        maximumFractionDigits: Math.max(decimals, 2),
      });
    }
    return trimmed;
  }
  return value.toLocaleString('en-US', {
    minimumFractionDigits: Number.isInteger(value) ? 0 : 2,
    maximumFractionDigits: 2,
  });
}

export function formatSignedPct(value: DecimalValue | null | undefined): string {
  const num = toDecimalNumber(value);
  const sign = num > 0 ? '+' : '';
  return `${sign}${num.toFixed(2)}%`;
}

export function formatSignedBps(bps: number | null | undefined): string {
  if (bps === null || bps === undefined || !Number.isFinite(bps)) {
    return '0 bps';
  }
  const rounded = Math.round(bps);
  const sign = rounded > 0 ? '+' : '';
  return `${sign}${rounded} bps`;
}

export function formatMmSs(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) {
    return '00:00';
  }
  const whole = Math.floor(seconds);
  const mins = Math.floor(whole / 60);
  const secs = whole % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export function formatCategoryLabel(category: DiscrepancyCategory | string): string {
  return category.replace(/_/g, ' ');
}

export function formatAcousticMarker(marker: AcousticMarker | string): string {
  return marker.replace(/_/g, ' ');
}

export function formatUnitDisplay(unit?: string | null): string {
  if (!unit) return '';
  const raw = unit.trim();
  const upper = raw.toUpperCase();
  switch (upper) {
    case 'USD_MILLIONS':
      return '$ in Millions';
    case 'USD_BILLIONS':
      return '$ in Billions';
    case 'INR_CRORES':
      return '₹ Crores';
    case 'INR_LAKHS':
      return '₹ Lakhs';
    case 'PCT':
    case 'PERCENT':
      return '%';
    case 'DAYS':
      return 'Days';
    case 'BPS':
      return 'bps';
    default:
      return raw.replace(/_/g, ' ');
  }
}

export type FeedCategoryFilter = 'ALL' | 'QUARTERLY' | 'ANNUAL' | 'IPO' | 'SURROUNDING_NEWS';

export interface LiveFeedNewsItem {
  id: string;
  category: 'QUARTERLY' | 'ANNUAL' | 'IPO' | 'SURROUNDING_NEWS';
  form_or_tag: string;
  ticker: string | null;
  company_name: string;
  headline: string;
  summary: string;
  source: string;
  published_at: string;
  url: string;
  has_completed_audit: boolean;
  dataset_key: DatasetKey | null;
  inspect_query: string;
}

export interface LiveFeedResponse {
  status: string;
  category: FeedCategoryFilter;
  query: string;
  total: number;
  counts_by_category: Record<string, number>;
  updated_at_iso: string;
  items: LiveFeedNewsItem[];
}

export interface CompanyLatestFilingInfo {
  form: string;
  category: string;
  fiscal_period: string;
  filing_date: string;
  report_date: string;
  accession_number: string;
  official_filing_url: string;
  pdf_download_url: string;
  pdf_filename: string;
  audio_download_url: string | null;
  audio_filename: string | null;
}

export interface CompanyFilingMetricItem {
  concept?: string;
  label: string;
  unit: string;
  period_type?: string;
  current_value: string;
  prior_value: string;
  current_period_end?: string;
  prior_period_end?: string;
  delta_pct: string;
  delta_bps: number;
}

export interface CompanyRecentFilingRow {
  form: string;
  category: string;
  filing_date: string;
  report_date: string;
  accession_number: string;
  official_url: string;
}

export interface CompanySurroundingNewsItem {
  id: string;
  headline: string;
  source: string;
  published_at: string;
  category: string;
  url: string;
  summary: string;
}

export interface CompanyFilingBrief {
  ticker: string;
  company_name: string;
  identifier: string;
  jurisdiction: string;
  dataset_key: DatasetKey;
  has_completed_audit: boolean;
  completed_audit_id: string | null;
  latest_filing: CompanyLatestFilingInfo;
  key_metrics: Record<string, CompanyFilingMetricItem>;
  recent_filings: CompanyRecentFilingRow[];
  surrounding_news: CompanySurroundingNewsItem[];
  fetched_at_iso: string;
}

export interface GrillQuestionOption {
  label: string;
  value: string;
  description?: string;
  recommended?: boolean;
}

export interface GrillQuestionSpec {
  id: string;
  kind?: string;
  question: string;
  options: GrillQuestionOption[];
  allow_other?: boolean;
  other_placeholder?: string;
  requires_pdf_upload?: boolean;
  requires_audio_upload?: boolean;
}

export interface AutoPreparePlan {
  query: string;
  resolved: boolean;
  ready_for_zero_touch: boolean;
  needs_user_input: boolean;
  company_name: string;
  ticker: string;
  dataset_key: DatasetKey;
  fiscal_period: string;
  filing_form: string;
  filing_date: string;
  pdf_ready: boolean;
  pdf_download_url: string | null;
  pdf_filename: string | null;
  audio_ready: boolean;
  audio_source_kind: string;
  audio_download_url: string | null;
  audio_filename: string | null;
  recommended_mode: 'fast' | 'thorough';
  status_headline: string;
  questions: GrillQuestionSpec[];
}


