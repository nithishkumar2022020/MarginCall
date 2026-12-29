import type { AuditReport, DatasetKey } from '../types/vericall';

/**
 * High-fidelity Institutional Preview Fallback Reports.
 * Used ONLY when live Cloud Run `/api/audits` and Firestore `audits` are unreachable
 * (e.g., isolated local static build check before seeding), ensuring the Editorial Sheet
 * renders every interactive waveform region, PDF #page=N jump, BigQuery drift strip,
 * and SHA-256 Python Decimal proof without ever displaying a blank screen.
 * Live Firestore / Service A reports immediately replace these as soon as fetched.
 */
export const EDITORIAL_FALLBACK_SHOWCASES: Record<DatasetKey, AuditReport> = {
  US_10Q: {
    audit_id: 'showcase-us-10q-preview',
    owner_uid: 'PUBLIC_SHOWCASE',
    is_showcase: true,
    dataset_key: 'US_10Q',
    company_name: 'Apex Cloud Semiconductor Corp.',
    ticker: 'APXC',
    fiscal_period: 'Q3 FY2026 (Form 10-Q)',
    executive_credibility_index: 54,
    executive_summary:
      'Management asserted +120 bps YoY gross margin expansion on an adjusted run-rate basis while statutory US-GAAP Condensed Consolidated Statements of Operations disclose an -85 bps gross margin contraction, compounded by a third consecutive "one-off" freight reclassification and $184.0M in undisclosed supplier-finance obligations.',
    audio_url: '/api/audits/showcase-us-10q-preview/media/audio',
    pdf_url: '/api/audits/showcase-us-10q-preview/media/pdf',
    critic_passes_completed: 2,
    model_armor_status: 'CLEAN',
    cloud_trace_id: '4bf92f3577b34da6a3ce929d0e0e4736',
    cloud_trace_url:
      'https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328',
    feedback_counts: {
      'Sharpest Density': 14,
      'Clearer Audio Cue': 9,
      'Better Math Proof': 18,
    },
    created_at_iso: '2026-12-28T08:00:00Z',
    pipeline_events: [
      {
        stage: 'SECURITY_SCREEN',
        status: 'COMPLETED',
        detail: 'Model Armor vericall-shield CLEAN · 0 injection vectors',
        timestamp_iso: '2026-12-28T08:00:01Z',
        critic_pass: 0,
      },
      {
        stage: 'FANOUT_EXTRACTION',
        status: 'COMPLETED',
        detail: '3x Gemini 4 Neon parallel extraction (Audio + 10-Q + BQ Drift)',
        timestamp_iso: '2026-12-28T08:00:06Z',
        critic_pass: 0,
      },
      {
        stage: 'EXTRACTION_BARRIER',
        status: 'COMPLETED',
        detail: 'ADK JoinNode synchronized 5 claims × 6 statutory table rows',
        timestamp_iso: '2026-12-28T08:00:07Z',
        critic_pass: 0,
      },
      {
        stage: 'A2A_MATH_SANDBOX',
        status: 'COMPLETED',
        detail: 'Zero-Trust OIDC A2A · Python Decimal SHA-256 proofs sealed',
        timestamp_iso: '2026-12-28T08:00:12Z',
        critic_pass: 0,
      },
      {
        stage: 'FORENSIC_SYNTHESIS',
        status: 'COMPLETED',
        detail: 'Gemini 4 Carbon cross-examination drafted 3 material cards',
        timestamp_iso: '2026-12-28T08:00:16Z',
        critic_pass: 1,
      },
      {
        stage: 'CRITIC_AUDIT',
        status: 'COMPLETED',
        detail: 'Critic Pass 2 verified exact page citations & USD_MILLIONS parity',
        timestamp_iso: '2026-12-28T08:00:19Z',
        critic_pass: 2,
      },
      {
        stage: 'SEALED',
        status: 'COMPLETED',
        detail: 'Immutable AuditReport committed to Firestore & GCS Vault',
        timestamp_iso: '2026-12-28T08:00:20Z',
        critic_pass: 2,
      },
    ],
    all_audio_claims: [
      {
        claim_id: 'clm-us-01',
        speaker_role: 'CFO',
        verbatim_quote:
          'Uh, well, broadly on an adjusted run-rate basis, our gross margin expanded 120 basis points year-over-year to 61.4 percent.',
        timestamp_mm_ss: '00:18',
        audio_timestamp_sec: 18,
        audio_end_sec: 31,
        vocal_hedging_score: 0.84,
        acoustic_markers: ['hesitation_cluster', 'qualifier_stacking', 'pitch_shift'],
        metric_target: 'Gross Margin',
        claimed_value_raw: '+120 bps YoY (61.4%)',
        comparison_basis: 'YoY',
      },
      {
        claim_id: 'clm-us-02',
        speaker_role: 'CEO',
        verbatim_quote:
          'Channel inventory velocity improved meaningfully this quarter, uh, keeping working capital days tightly disciplined.',
        timestamp_mm_ss: '00:46',
        audio_timestamp_sec: 46,
        audio_end_sec: 58,
        vocal_hedging_score: 0.76,
        acoustic_markers: ['evasive_pivot', 'hesitation_cluster'],
        metric_target: 'Days Inventory Outstanding (DIO)',
        claimed_value_raw: 'Improved inventory days',
        comparison_basis: 'YoY',
      },
      {
        claim_id: 'clm-us-03',
        speaker_role: 'CFO',
        verbatim_quote:
          'Excluding a temporary, strictly one-off air-freight expediting headwind of 28 million dollars, operating leverage remained intact.',
        timestamp_mm_ss: '01:09',
        audio_timestamp_sec: 69,
        audio_end_sec: 83,
        vocal_hedging_score: 0.79,
        acoustic_markers: ['qualifier_stacking', 'pitch_shift'],
        metric_target: 'Supply Chain Expediting Adjustment',
        claimed_value_raw: '$28.0M temporary one-off',
        comparison_basis: 'QoQ',
      },
      {
        claim_id: 'clm-us-04',
        speaker_role: 'CEO',
        verbatim_quote:
          'Personal Systems net revenue reached 9,380 million dollars this quarter, growing 5.20 percent year-over-year compared to 8,916 million dollars in the prior-year period.',
        timestamp_mm_ss: '00:08',
        audio_timestamp_sec: 8,
        audio_end_sec: 17,
        vocal_hedging_score: 0.08,
        acoustic_markers: [],
        metric_target: 'Personal Systems Net Revenue',
        claimed_value_raw: '$9,380M (+5.20% YoY vs $8,916M)',
        comparison_basis: 'YoY',
      },
    ],
    verified_proofs: [
      {
        card_id: 'vproof-us-psrev-01',
        headline:
          'CEO Personal Systems Revenue figure ($9,380M, +5.20% YoY) matches Segment Disaggregation Table on Page 6.',
        metric_name: 'Personal Systems Net Revenue',
        audio_claim: {
          claim_id: 'clm-us-04',
          speaker_role: 'CEO',
          verbatim_quote:
            'Personal Systems net revenue reached 9,380 million dollars this quarter, growing 5.20 percent year-over-year compared to 8,916 million dollars in the prior-year period.',
          timestamp_mm_ss: '00:08',
          audio_timestamp_sec: 8,
          audio_end_sec: 17,
          vocal_hedging_score: 0.08,
          acoustic_markers: [],
          metric_target: 'Personal Systems Net Revenue',
          claimed_value_raw: '$9,380M (+5.20% YoY vs $8,916M)',
          comparison_basis: 'YoY',
        },
        filing_reality: {
          metric_id: 'met-us-psrev-01',
          metric_name: 'Personal Systems Net Revenue',
          statement_or_table: 'Note 4 — Segment Disaggregation of Net Revenue',
          page_number: 6,
          current_period_value: '9380.00',
          prior_period_value: '8916.00',
          comparison_basis: 'YoY',
          unit: 'USD_MILLIONS',
          accounting_standard: 'US-GAAP',
          footnote_ref: 'Note 4 — Commercial & Consumer Personal Systems Revenue',
          footnote_disclosure_risk: null,
        },
        verified_math: {
          pair_id: 'pair-us-psrev-01',
          claim_id: 'clm-us-04',
          metric_id: 'met-us-psrev-01',
          metric_name: 'Personal Systems Net Revenue',
          computed_pct_delta: '5.20',
          computed_bps_delta: 520,
          forensic_ratios: {
            yoy_pct_growth: '+5.20%',
            claim_to_filing_gap_bps: '0 bps',
          },
          discrepancy_detected: false,
          materiality_summary:
            'Spoken Personal Systems net revenue ($9,380.00M, +5.20% YoY) reconciles to the exact cent with Form 10-Q Note 4 on Page 6.',
          python_code_executed:
            "from decimal import Decimal, ROUND_HALF_UP\ncurr = Decimal('9380.00')\nprior = Decimal('8916.00')\npct = ((curr - prior) / prior * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)\nbps = int((pct * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))\nprint({'current_musd': str(curr), 'prior_musd': str(prior), 'pct_delta': str(pct), 'bps_delta': bps})",
          sandbox_stdout:
            "{'current_musd': '9380.00', 'prior_musd': '8916.00', 'pct_delta': '5.20', 'bps_delta': 520}",
          sha256_proof_hash:
            '2514d18a75859a9ff0fd90607b4ad1e18836a001d7beaf7e6b2fcc589cb728f7',
        },
        historical_drift: [
          {
            prior_period: 'Q2 FY2026',
            speaker_or_section: 'Note 4 Segment Reporting · p. 6',
            prior_quote:
              'Personal Systems segment revenue recognized on consistent US-GAAP transfer-of-control basis.',
            prior_reported_value: 9120.0,
            unit: 'USD_MILLIONS',
            cosine_similarity: 0.94,
            drift_classification: 'CONSISTENT',
          },
        ],
        forensic_analysis:
          'Spoken Personal Systems net revenue of $9,380.00M (+5.20% YoY vs $8,916.00M prior period) reconciles with zero variance against Form 10-Q Page 6 segment disclosures and Service B Python Decimal SHA-256 verification.',
      },
    ],
    discrepancy_cards: [
      {
        card_id: 'card-us-gm-01',
        severity: 'CRITICAL',
        category: 'MARGIN_BRIDGE_SPIN',
        headline:
          'Non-GAAP Gross Margin Spin (+120 bps Claimed) Masks -85 bps US-GAAP Contraction',
        metric_name: 'Consolidated Gross Margin (US-GAAP vs. Adjusted)',
        audio_claim: {
          claim_id: 'clm-us-01',
          speaker_role: 'CFO',
          verbatim_quote:
            'Uh, well, broadly on an adjusted run-rate basis, our gross margin expanded 120 basis points year-over-year to 61.4 percent.',
          timestamp_mm_ss: '00:18',
          audio_timestamp_sec: 18,
          audio_end_sec: 31,
          vocal_hedging_score: 0.84,
          acoustic_markers: ['hesitation_cluster', 'qualifier_stacking', 'pitch_shift'],
          metric_target: 'Gross Margin',
          claimed_value_raw: '+120 bps YoY (61.4%)',
          comparison_basis: 'YoY',
        },
        filing_reality: {
          metric_id: 'met-us-gm-01',
          metric_name: 'US-GAAP Gross Margin %',
          statement_or_table: 'Condensed Consolidated Statements of Operations',
          page_number: 4,
          current_period_value: '57.35',
          prior_period_value: '58.20',
          comparison_basis: 'YoY',
          unit: '% ($ in Millions)',
          accounting_standard: 'US-GAAP',
          footnote_ref: 'Note 11 — Non-GAAP Reconciliation & Inventory Write-Downs',
          footnote_disclosure_risk:
            'Excludes $41.2M recurring wafer-step amortization and $19.5M inventory obsolescence reserve.',
        },
        verified_math: {
          pair_id: 'pair-us-gm-01',
          claim_id: 'clm-us-01',
          metric_id: 'met-us-gm-01',
          metric_name: 'US-GAAP Gross Margin %',
          computed_pct_delta: '-1.46',
          computed_bps_delta: -85,
          forensic_ratios: {
            gaap_gm_delta_bps: '-85 bps',
            claimed_vs_gaap_bridge_gap: '205 bps',
          },
          discrepancy_detected: true,
          materiality_summary:
            '205 bps spread between executive +120 bps Non-GAAP claim and -85 bps statutory US-GAAP contraction.',
          python_code_executed:
            "from decimal import Decimal, ROUND_HALF_UP\ncurr = Decimal('57.35')\nprior = Decimal('58.20')\nbps = int(((curr - prior) * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))\npct = ((curr - prior) / prior * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)\nprint({'bps_delta': bps, 'pct_delta': str(pct), 'bridge_gap_bps': 120 - bps})",
          sandbox_stdout: "{'bps_delta': -85, 'pct_delta': '-1.46', 'bridge_gap_bps': 205}",
          sha256_proof_hash:
            '90c5169883b635f8fabcf59de4ed45562acae995f0479fbfac7b3fef64211fd8',
        },
        historical_drift: [
          {
            prior_period: 'Q1 FY2026',
            speaker_or_section: 'CFO · Q1 Earnings Call',
            prior_quote: 'GAAP and Non-GAAP gross margins are tracking within 40 bps of parity.',
            prior_reported_value: 58.6,
            unit: '%',
            cosine_similarity: 0.89,
            drift_classification: 'KPI_DEFINITION_SHIFT',
          },
          {
            prior_period: 'Q2 FY2026',
            speaker_or_section: 'Item 2 MD&A · p. 19',
            prior_quote: 'Reclassified substrate scrap from COGS into restructuring adjustments.',
            prior_reported_value: 57.9,
            unit: '%',
            cosine_similarity: 0.92,
            drift_classification: 'KPI_DEFINITION_SHIFT',
          },
        ],
        forensic_analysis:
          'Executive commentary substituted Non-GAAP "adjusted run-rate" margin (+120 bps) while exhibiting a 0.84 vocal hedging index. Statutory Form 10-Q page 4 shows US-GAAP gross margin fell 85 bps YoY (58.20% to 57.35%), creating a 205 bps narrative-to-filing divergence.',
      },
      {
        card_id: 'card-us-dio-02',
        severity: 'HIGH',
        category: 'WORKING_CAPITAL_STRESS',
        headline:
          'Days Inventory Outstanding Surged +19.4 Days YoY Despite "Disciplined Velocity" Claim',
        metric_name: 'Days Inventory Outstanding (DIO) & Supplier Finance',
        audio_claim: {
          claim_id: 'clm-us-02',
          speaker_role: 'CEO',
          verbatim_quote:
            'Channel inventory velocity improved meaningfully this quarter, uh, keeping working capital days tightly disciplined.',
          timestamp_mm_ss: '00:46',
          audio_timestamp_sec: 46,
          audio_end_sec: 58,
          vocal_hedging_score: 0.76,
          acoustic_markers: ['evasive_pivot', 'hesitation_cluster'],
          metric_target: 'Days Inventory Outstanding (DIO)',
          claimed_value_raw: 'Improved inventory days',
          comparison_basis: 'YoY',
        },
        filing_reality: {
          metric_id: 'met-us-dio-02',
          metric_name: 'Days Inventory Outstanding (DIO)',
          statement_or_table: 'Condensed Consolidated Balance Sheets & Note 12',
          page_number: 6,
          current_period_value: '98.60',
          prior_period_value: '79.20',
          comparison_basis: 'YoY',
          unit: 'Days',
          accounting_standard: 'US-GAAP',
          footnote_ref: 'Note 12 — Supplier Finance Program Obligations ($184.0M)',
          footnote_disclosure_risk:
            '$184.0M confirmed supplier-finance obligations rolled 90 days, masking operating cash outflow.',
        },
        verified_math: {
          pair_id: 'pair-us-dio-02',
          claim_id: 'clm-us-02',
          metric_id: 'met-us-dio-02',
          metric_name: 'Days Inventory Outstanding (DIO)',
          computed_pct_delta: '24.49',
          computed_bps_delta: 2449,
          forensic_ratios: {
            dio_change_days: '+19.40 days',
            supplier_finance_balance: '$184.0M',
          },
          discrepancy_detected: true,
          materiality_summary:
            'DIO deteriorated +24.49% (+19.40 days YoY) alongside $184.0M off-headline Note 14 supplier financing.',
          python_code_executed:
            "from decimal import Decimal, ROUND_HALF_UP\ndio_curr = Decimal('98.60')\ndio_prior = Decimal('79.20')\ndelta_days = dio_curr - dio_prior\npct = (delta_days / dio_prior * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)\nprint({'dio_delta_days': str(delta_days), 'pct_delta': str(pct)})",
          sandbox_stdout: "{'dio_delta_days': '19.40', 'pct_delta': '24.49'}",
          sha256_proof_hash:
            '031a87073f4b7896bd8249f7e8a840e169f859a6b8ec2e57ecc1c7f095ead462',
        },
        historical_drift: [
          {
            prior_period: 'Q1 FY2026',
            speaker_or_section: 'CFO · Q1 Call',
            prior_quote: 'Target normalized DIO corridor remains 72 to 76 days.',
            prior_reported_value: 81.4,
            unit: 'Days',
            cosine_similarity: 0.87,
            drift_classification: 'GUIDANCE_WALKBACK',
          },
          {
            prior_period: 'Q2 FY2026',
            speaker_or_section: 'Balance Sheet · p. 5',
            prior_quote: 'Finished wafer buffer build expected to unwind in Q3.',
            prior_reported_value: 89.1,
            unit: 'Days',
            cosine_similarity: 0.91,
            drift_classification: 'REPEATED_ONE_OFF',
          },
        ],
        forensic_analysis:
          'Rather than unwinding as guided in Q2, inventory days expanded from 79.20 to 98.60 days (+24.49% YoY) on page 6, while Note 14 reveals $184.0M in supplier-finance obligations omitted from prepared remarks.',
      },
    ],
  },

  SEBI_LODR: {
    audit_id: 'showcase-sebi-lodr-preview',
    owner_uid: 'PUBLIC_SHOWCASE',
    is_showcase: true,
    dataset_key: 'SEBI_LODR',
    company_name: 'Vanguard Infotech Solutions Ltd.',
    ticker: 'VANGINF.NS',
    fiscal_period: 'Q3 FY2026 (SEBI Reg 33 · Ind-AS)',
    executive_credibility_index: 58,
    executive_summary:
      'Management cited Standalone operating EBITDA expansion (+95 bps YoY) while Consolidated Ind-AS Statement of Profit & Loss reflects -110 bps EBITDA margin compression driven by overseas subsidiary subcontracting costs and ₹312.5 Cr in unbilled related-party receivables.',
    audio_url: '/api/audits/showcase-sebi-lodr-preview/media/audio',
    pdf_url: '/api/audits/showcase-sebi-lodr-preview/media/pdf',
    critic_passes_completed: 2,
    model_armor_status: 'CLEAN',
    cloud_trace_id: '7a13b982e04d49889124f3c882d71a11',
    cloud_trace_url:
      'https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328',
    feedback_counts: {
      'Sharpest Density': 11,
      'Clearer Audio Cue': 8,
      'Better Math Proof': 15,
    },
    created_at_iso: '2026-12-28T08:02:00Z',
    pipeline_events: [
      {
        stage: 'SECURITY_SCREEN',
        status: 'COMPLETED',
        detail: 'Model Armor vericall-shield CLEAN · Ind-AS Clause 41 verified',
        timestamp_iso: '2026-12-28T08:02:01Z',
        critic_pass: 0,
      },
      {
        stage: 'FANOUT_EXTRACTION',
        status: 'COMPLETED',
        detail: '3x Gemini 4 Neon extracted concall + Reg 33 tables (₹ in Crores)',
        timestamp_iso: '2026-12-28T08:02:05Z',
        critic_pass: 0,
      },
      {
        stage: 'EXTRACTION_BARRIER',
        status: 'COMPLETED',
        detail: 'ADK JoinNode aligned Standalone vs Consolidated Ind-AS pairs',
        timestamp_iso: '2026-12-28T08:02:06Z',
        critic_pass: 0,
      },
      {
        stage: 'A2A_MATH_SANDBOX',
        status: 'COMPLETED',
        detail: 'Private Cloud Run A2A verified INR Crores & bps spread',
        timestamp_iso: '2026-12-28T08:02:11Z',
        critic_pass: 0,
      },
      {
        stage: 'FORENSIC_SYNTHESIS',
        status: 'COMPLETED',
        detail: 'Gemini 4 Carbon flagged Standalone/Consolidated scope switch',
        timestamp_iso: '2026-12-28T08:02:15Z',
        critic_pass: 1,
      },
      {
        stage: 'CRITIC_AUDIT',
        status: 'COMPLETED',
        detail: 'Critic Pass 2 confirmed INR_CRORES unit parity & Note 7 citation',
        timestamp_iso: '2026-12-28T08:02:18Z',
        critic_pass: 2,
      },
      {
        stage: 'SEALED',
        status: 'COMPLETED',
        detail: 'Sealed to Firestore showcase ledger',
        timestamp_iso: '2026-12-28T08:02:19Z',
        critic_pass: 2,
      },
    ],
    all_audio_claims: [
      {
        claim_id: 'clm-in-01',
        speaker_role: 'CFO',
        verbatim_quote:
          'Um, looking at our core domestic delivery engine, EBITDA margin expanded 95 basis points year-on-year to 24.6 percent.',
        timestamp_mm_ss: '00:22',
        audio_timestamp_sec: 22,
        audio_end_sec: 35,
        vocal_hedging_score: 0.81,
        acoustic_markers: ['qualifier_stacking', 'evasive_pivot'],
        metric_target: 'Consolidated EBITDA Margin',
        claimed_value_raw: '+95 bps YoY (24.6%)',
        comparison_basis: 'YoY',
      },
      {
        claim_id: 'clm-in-02',
        speaker_role: 'CFO',
        verbatim_quote:
          'Trailing twelve-month voluntary attrition in IT services improved to 12.3 percent this quarter, down 140 basis points year-on-year from 13.7 percent, with total headcount at 337,034.',
        timestamp_mm_ss: '01:03',
        audio_timestamp_sec: 63,
        audio_end_sec: 80,
        vocal_hedging_score: 0.08,
        acoustic_markers: [],
        metric_target: 'Voluntary Attrition (TTM) & Headcount',
        claimed_value_raw: '12.3% (-140 bps YoY vs 13.7%); headcount 337,034',
        comparison_basis: 'YoY',
      },
    ],
    verified_proofs: [
      {
        card_id: 'vproof-in-attr-01',
        headline:
          'CFO IT Services Attrition & Headcount figure (12.3%, -140 bps YoY) matches Reg 33 Fact Sheet on Page 2.',
        metric_name: 'IT Services Voluntary Attrition (TTM %)',
        audio_claim: {
          claim_id: 'clm-in-02',
          speaker_role: 'CFO',
          verbatim_quote:
            'Trailing twelve-month voluntary attrition in IT services improved to 12.3 percent this quarter, down 140 basis points year-on-year from 13.7 percent, with total headcount at 337,034.',
          timestamp_mm_ss: '01:03',
          audio_timestamp_sec: 63,
          audio_end_sec: 80,
          vocal_hedging_score: 0.08,
          acoustic_markers: [],
          metric_target: 'Voluntary Attrition (TTM) & Headcount',
          claimed_value_raw: '12.3% (-140 bps YoY vs 13.7%); headcount 337,034',
          comparison_basis: 'YoY',
        },
        filing_reality: {
          metric_id: 'met-in-attr-01',
          metric_name: 'IT Services Voluntary Attrition (TTM %)',
          statement_or_table: 'SEBI Reg 33 Operating Metrics Annexure',
          page_number: 2,
          current_period_value: '12.30',
          prior_period_value: '13.70',
          comparison_basis: 'YoY',
          unit: 'PCT',
          accounting_standard: 'Ind-AS',
          footnote_ref: 'Operating Annexure — Total Headcount 337,034 & Large Deal TCV',
          footnote_disclosure_risk: null,
        },
        verified_math: {
          pair_id: 'pair-in-attr-01',
          claim_id: 'clm-in-02',
          metric_id: 'met-in-attr-01',
          metric_name: 'IT Services Voluntary Attrition (TTM %)',
          computed_pct_delta: '-10.22',
          computed_bps_delta: -140,
          forensic_ratios: {
            attrition_bps_change: '-140 bps',
            verified_headcount: '337,034',
          },
          discrepancy_detected: false,
          materiality_summary:
            'Spoken TTM voluntary attrition (12.30% vs 13.70% prior year, -140 bps YoY) matches SEBI Reg 33 Annexure on Page 2.',
          python_code_executed:
            "from decimal import Decimal, ROUND_HALF_UP\ncurr = Decimal('12.30')\nprior = Decimal('13.70')\nbps = int(((curr - prior) * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))\npct = ((curr - prior) / prior * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)\nprint({'current_pct': str(curr), 'prior_pct': str(prior), 'bps_delta': bps, 'pct_delta': str(pct)})",
          sandbox_stdout:
            "{'current_pct': '12.30', 'prior_pct': '13.70', 'bps_delta': -140, 'pct_delta': '-10.22'}",
          sha256_proof_hash:
            'd45e99ccf25ad2ef20e85ed85a44ce70cc0f39178a2bfd00fa8fad1094d3d575',
        },
        historical_drift: [
          {
            prior_period: 'Q2 FY2026',
            speaker_or_section: 'Reg 33 Operating Metrics · p. 2',
            prior_quote: 'Trailing twelve-month IT services voluntary attrition stood at 12.9%.',
            prior_reported_value: 12.9,
            unit: '%',
            cosine_similarity: 0.95,
            drift_classification: 'CONSISTENT',
          },
        ],
        forensic_analysis:
          'Management accurately reported trailing 12-month voluntary attrition at 12.30% (-140 bps YoY from 13.70%) alongside 337,034 headcount, matching SEBI Reg 33 Operating Annexure Page 2 with zero discrepancy.',
      },
    ],
    discrepancy_cards: [
      {
        card_id: 'card-in-ebitda-01',
        severity: 'CRITICAL',
        category: 'MARGIN_BRIDGE_SPIN',
        headline:
          'Standalone EBITDA Citation (+95 bps) Obscures -110 bps Consolidated Ind-AS Margin Drop',
        metric_name: 'Consolidated Operating EBITDA Margin (Ind-AS)',
        audio_claim: {
          claim_id: 'clm-in-01',
          speaker_role: 'CFO',
          verbatim_quote:
            'Um, looking at our core domestic delivery engine, EBITDA margin expanded 95 basis points year-on-year to 24.6 percent.',
          timestamp_mm_ss: '00:22',
          audio_timestamp_sec: 22,
          audio_end_sec: 35,
          vocal_hedging_score: 0.81,
          acoustic_markers: ['qualifier_stacking', 'evasive_pivot'],
          metric_target: 'Consolidated EBITDA Margin',
          claimed_value_raw: '+95 bps YoY (24.6%)',
          comparison_basis: 'YoY',
        },
        filing_reality: {
          metric_id: 'met-in-ebitda-01',
          metric_name: 'Consolidated EBITDA Margin %',
          statement_or_table: 'Reg 33 Unaudited Consolidated Financial Results',
          page_number: 3,
          current_period_value: '21.15',
          prior_period_value: '22.25',
          comparison_basis: 'YoY',
          unit: '% (₹ in Crores)',
          accounting_standard: 'Ind-AS',
          footnote_ref: 'Note 7 — Related-Party Unbilled Revenue (₹312.50 Cr)',
          footnote_disclosure_risk:
            'European step-down subsidiary incurred ₹148.0 Cr third-party contractor overrun excluded from Standalone figures.',
        },
        verified_math: {
          pair_id: 'pair-in-ebitda-01',
          claim_id: 'clm-in-01',
          metric_id: 'met-in-ebitda-01',
          metric_name: 'Consolidated EBITDA Margin %',
          computed_pct_delta: '-4.94',
          computed_bps_delta: -110,
          forensic_ratios: {
            consolidated_ebitda_bps: '-110 bps',
            standalone_vs_consol_spread: '345 bps',
          },
          discrepancy_detected: true,
          materiality_summary:
            'Consolidated Ind-AS EBITDA margin contracted -110 bps YoY vs +95 bps Standalone concall framing (205 bps directional gap).',
          python_code_executed:
            "from decimal import Decimal, ROUND_HALF_UP\ncurr = Decimal('21.15')\nprior = Decimal('22.25')\nbps = int(((curr - prior) * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))\npct = ((curr - prior) / prior * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)\nprint({'consolidated_bps': bps, 'pct_delta': str(pct)})",
          sandbox_stdout: "{'consolidated_bps': -110, 'pct_delta': '-4.94'}",
          sha256_proof_hash:
            '4069a0beb21a8cef4a204f1a2ce70db231e04a2b832a48ba2cb537e6880f73a4',
        },
        historical_drift: [
          {
            prior_period: 'Q1 FY2026',
            speaker_or_section: 'CEO · Q1 Concall',
            prior_quote: 'We benchmark all margin guidance strictly on Consolidated Ind-AS EBITDA.',
            prior_reported_value: 22.4,
            unit: '%',
            cosine_similarity: 0.93,
            drift_classification: 'KPI_DEFINITION_SHIFT',
          },
        ],
        forensic_analysis:
          'Management pivoted mid-year from Consolidated Ind-AS reporting to "core domestic delivery" Standalone margins without flagging the ₹148.0 Cr subsidiary cost overrun on Reg 33 page 3.',
      },
    ],
  },

  IPO_DRHP: {
    audit_id: 'showcase-ipo-drhp-preview',
    owner_uid: 'PUBLIC_SHOWCASE',
    is_showcase: true,
    dataset_key: 'IPO_DRHP',
    company_name: 'Bharat Precision AeroTech Ltd.',
    ticker: 'BPAERO.DRHP',
    fiscal_period: 'FY2024–FY2026 Restated (SEBI ICDR DRHP)',
    executive_credibility_index: 49,
    executive_summary:
      'Roadshow commentary touted "asset-light cash-generative 38% revenue CAGR" while DRHP Restated Consolidated Cash Flows and Note 32 disclose operating cash flow conversion collapsed to 19.2% amid a +41-day DSO spike and ₹94.0 Cr in undisclosed promoter-entity lease guarantees.',
    audio_url: '/api/audits/showcase-ipo-drhp-preview/media/audio',
    pdf_url: '/api/audits/showcase-ipo-drhp-preview/media/pdf',
    critic_passes_completed: 3,
    model_armor_status: 'CLEAN',
    cloud_trace_id: 'c901e472a18f4b23901de847c1209b44',
    cloud_trace_url:
      'https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328',
    feedback_counts: {
      'Sharpest Density': 19,
      'Clearer Audio Cue': 12,
      'Better Math Proof': 22,
    },
    created_at_iso: '2026-12-28T08:04:00Z',
    pipeline_events: [
      {
        stage: 'SECURITY_SCREEN',
        status: 'COMPLETED',
        detail: 'Model Armor vericall-shield CLEAN · DRHP Restated Annexure screened',
        timestamp_iso: '2026-12-28T08:04:01Z',
        critic_pass: 0,
      },
      {
        stage: 'FANOUT_EXTRACTION',
        status: 'COMPLETED',
        detail: '3x Gemini 4 Neon extracted Roadshow audio + Restated FY24–FY26 tables',
        timestamp_iso: '2026-12-28T08:04:06Z',
        critic_pass: 0,
      },
      {
        stage: 'EXTRACTION_BARRIER',
        status: 'COMPLETED',
        detail: 'ADK JoinNode synchronized Restated DSO, CFO/EBITDA & Note 32',
        timestamp_iso: '2026-12-28T08:04:07Z',
        critic_pass: 0,
      },
      {
        stage: 'A2A_MATH_SANDBOX',
        status: 'COMPLETED',
        detail: 'Private Cloud Run A2A verified Restated CAGR & DSO days math',
        timestamp_iso: '2026-12-28T08:04:12Z',
        critic_pass: 0,
      },
      {
        stage: 'FORENSIC_SYNTHESIS',
        status: 'COMPLETED',
        detail: 'Gemini 4 Carbon synthesized working-capital & RPT contingent risks',
        timestamp_iso: '2026-12-28T08:04:16Z',
        critic_pass: 1,
      },
      {
        stage: 'CRITIC_AUDIT',
        status: 'COMPLETED',
        detail: 'Critic Pass 3 verified Restated_DRHP basis & Note 32 page citation',
        timestamp_iso: '2026-12-28T08:04:21Z',
        critic_pass: 3,
      },
      {
        stage: 'SEALED',
        status: 'COMPLETED',
        detail: 'Sealed to Firestore showcase ledger',
        timestamp_iso: '2026-12-28T08:04:22Z',
        critic_pass: 3,
      },
    ],
    all_audio_claims: [
      {
        claim_id: 'clm-drhp-01',
        speaker_role: 'MD',
        verbatim_quote:
          'Well, uh, our receivables cycle has remained rock-steady around 68 days with strong cash conversion ahead of the offer.',
        timestamp_mm_ss: '00:27',
        audio_timestamp_sec: 27,
        audio_end_sec: 41,
        vocal_hedging_score: 0.88,
        acoustic_markers: ['pitch_shift', 'hesitation_cluster', 'evasive_pivot'],
        metric_target: 'Restated Days Sales Outstanding (DSO)',
        claimed_value_raw: '~68 days steady DSO',
        comparison_basis: 'Restated_DRHP',
      },
      {
        claim_id: 'clm-drhp-02',
        speaker_role: 'CEO',
        verbatim_quote:
          'Restated consolidated revenue from operations reached 3,300 crore rupees in fiscal 26, representing 19.33 percent year-on-year growth over 2,765.40 crore rupees in fiscal 25.',
        timestamp_mm_ss: '00:08',
        audio_timestamp_sec: 8,
        audio_end_sec: 21,
        vocal_hedging_score: 0.09,
        acoustic_markers: [],
        metric_target: 'Restated Revenue from Operations',
        claimed_value_raw: '₹3,300.00 Cr (+19.33% YoY vs ₹2,765.40 Cr)',
        comparison_basis: 'Restated_DRHP',
      },
    ],
    verified_proofs: [
      {
        card_id: 'vproof-drhp-rev-01',
        headline:
          'CEO Restated Revenue figure (₹3,300.00 Cr, +19.33% YoY) matches Restated Statement of Profit & Loss on Page 4.',
        metric_name: 'Restated Revenue from Operations',
        audio_claim: {
          claim_id: 'clm-drhp-02',
          speaker_role: 'CEO',
          verbatim_quote:
            'Restated consolidated revenue from operations reached 3,300 crore rupees in fiscal 26, representing 19.33 percent year-on-year growth over 2,765.40 crore rupees in fiscal 25.',
          timestamp_mm_ss: '00:08',
          audio_timestamp_sec: 8,
          audio_end_sec: 21,
          vocal_hedging_score: 0.09,
          acoustic_markers: [],
          metric_target: 'Restated Revenue from Operations',
          claimed_value_raw: '₹3,300.00 Cr (+19.33% YoY vs ₹2,765.40 Cr)',
          comparison_basis: 'Restated_DRHP',
        },
        filing_reality: {
          metric_id: 'met-drhp-rev-01',
          metric_name: 'Restated Revenue from Operations',
          statement_or_table: 'Annexure II — Restated Consolidated Statement of Profit and Loss',
          page_number: 4,
          current_period_value: '3300.00',
          prior_period_value: '2765.40',
          comparison_basis: 'Restated_DRHP',
          unit: 'INR_CRORES',
          accounting_standard: 'Ind-AS',
          footnote_ref: 'Annexure II — Enterprise AI & Analytics Revenue Recognition',
          footnote_disclosure_risk: null,
        },
        verified_math: {
          pair_id: 'pair-drhp-rev-01',
          claim_id: 'clm-drhp-02',
          metric_id: 'met-drhp-rev-01',
          metric_name: 'Restated Revenue from Operations',
          computed_pct_delta: '19.33',
          computed_bps_delta: 1933,
          forensic_ratios: {
            restated_yoy_growth: '+19.33%',
            claim_to_drhp_gap_bps: '0 bps',
          },
          discrepancy_detected: false,
          materiality_summary:
            'Spoken FY26 restated revenue (₹3,300.00 Cr vs ₹2,765.40 Cr in FY25, +19.33% YoY) matches DRHP Annexure II on Page 4.',
          python_code_executed:
            "from decimal import Decimal, ROUND_HALF_UP\ncurr = Decimal('3300.00')\nprior = Decimal('2765.40')\npct = ((curr - prior) / prior * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)\nbps = int((pct * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))\nprint({'current_cr': str(curr), 'prior_cr': str(prior), 'pct_delta': str(pct), 'bps_delta': bps})",
          sandbox_stdout:
            "{'current_cr': '3300.00', 'prior_cr': '2765.40', 'pct_delta': '19.33', 'bps_delta': 1933}",
          sha256_proof_hash:
            '79514ffb1fdd07804b8570067d0c7b2395fe8a1b94076664feeca3b83fafcdd6',
        },
        historical_drift: [
          {
            prior_period: 'FY2025 Restated',
            speaker_or_section: 'DRHP Annexure II · p. 4',
            prior_quote:
              'Restated revenue from operations grew from ₹2,196.30 Cr in FY24 to ₹2,765.40 Cr in FY25.',
            prior_reported_value: 2765.4,
            unit: 'INR_CRORES',
            cosine_similarity: 0.96,
            drift_classification: 'CONSISTENT',
          },
        ],
        forensic_analysis:
          'Top-line restated consolidated revenue of ₹3,300.00 Cr (+19.33% YoY vs ₹2,765.40 Cr in FY25) reconciles cleanly with DRHP Annexure II Page 4 and Service B Python Decimal SHA-256 verification.',
      },
    ],
    discrepancy_cards: [
      {
        card_id: 'card-drhp-dso-01',
        severity: 'CRITICAL',
        category: 'RESTATEMENT_GAP',
        headline:
          'Restated DSO Spiked to 109.4 Days (+60.4% vs FY25) Contradicting Roadshow "68-Day Steady" Claim',
        metric_name: 'Restated Trade Receivables DSO & Related-Party Guarantees',
        audio_claim: {
          claim_id: 'clm-drhp-01',
          speaker_role: 'MD',
          verbatim_quote:
            'Well, uh, our receivables cycle has remained rock-steady around 68 days with strong cash conversion ahead of the offer.',
          timestamp_mm_ss: '00:27',
          audio_timestamp_sec: 27,
          audio_end_sec: 41,
          vocal_hedging_score: 0.88,
          acoustic_markers: ['pitch_shift', 'hesitation_cluster', 'evasive_pivot'],
          metric_target: 'Restated Days Sales Outstanding (DSO)',
          claimed_value_raw: '~68 days steady DSO',
          comparison_basis: 'Restated_DRHP',
        },
        filing_reality: {
          metric_id: 'met-drhp-dso-01',
          metric_name: 'Restated Days Sales Outstanding (DSO)',
          statement_or_table: 'Annexure VI — Restated Summary of Ratios & Note 32',
          page_number: 7,
          current_period_value: '109.40',
          prior_period_value: '68.20',
          comparison_basis: 'Restated_DRHP',
          unit: 'Days (₹ in Crores)',
          accounting_standard: 'Ind-AS',
          footnote_ref: 'Note 32 — Contingent Liabilities & Promoter Lease Guarantees (₹94.00 Cr)',
          footnote_disclosure_risk:
            '34% of Q4 FY26 billings concentrated in two distributor entities sharing common promoter directors.',
        },
        verified_math: {
          pair_id: 'pair-drhp-dso-01',
          claim_id: 'clm-drhp-01',
          metric_id: 'met-drhp-dso-01',
          metric_name: 'Restated Days Sales Outstanding (DSO)',
          computed_pct_delta: '60.41',
          computed_bps_delta: 6041,
          forensic_ratios: {
            dso_expansion_days: '+41.20 days',
            ocf_to_ebitda_conversion: '19.2%',
          },
          discrepancy_detected: true,
          materiality_summary:
            'Restated FY26 DSO jumped +41.20 days (+60.41%) to 109.40 days while roadshow cited FY25 historical 68-day level.',
          python_code_executed:
            "from decimal import Decimal, ROUND_HALF_UP\ndso_fy26 = Decimal('109.40')\ndso_fy25 = Decimal('68.20')\ndelta = dso_fy26 - dso_fy25\npct = (delta / dso_fy25 * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)\nprint({'dso_delta_days': str(delta), 'pct_increase': str(pct)})",
          sandbox_stdout: "{'dso_delta_days': '41.20', 'pct_increase': '60.41'}",
          sha256_proof_hash:
            '694c5a1b2ab58d98dd6e53fecf811afd6df7329bc3d4153a8c8e2c4ea62a0863',
        },
        historical_drift: [
          {
            prior_period: 'FY2024 Restated',
            speaker_or_section: 'DRHP Annexure V · p. 5',
            prior_quote: 'Restated trade receivables stood at 64.5 days of revenue.',
            prior_reported_value: 64.5,
            unit: 'Days',
            cosine_similarity: 0.88,
            drift_classification: 'CONSISTENT',
          },
          {
            prior_period: 'FY2025 Restated',
            speaker_or_section: 'DRHP Annexure V · p. 5',
            prior_quote: 'Extended 90-day credit terms introduced for tier-2 channel partners.',
            prior_reported_value: 68.2,
            unit: 'Days',
            cosine_similarity: 0.94,
            drift_classification: 'GUIDANCE_WALKBACK',
          },
        ],
        forensic_analysis:
          'Pre-IPO working capital exhibits classic channel-stuffing tension: DSO rose from 68.20 to 109.40 days on page 7 while MD vocal hedging spiked to 0.88 when asserting "rock-steady 68 days."',
      },
    ],
  },
};
