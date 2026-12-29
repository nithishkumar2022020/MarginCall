# MarginCall — Institutional Forensic Filing & Earnings Audit Terminal

<p align="center">
  <img src="docs/screenshots/00_margincall_banner.png" alt="MarginCall — Institutional Forensic Filing & Earnings Audit Terminal" width="560" />
</p>

**Live Production Terminal:** https://margincall-live.web.app · **Mirror:** https://gdp-event-kswtao.web.app · **Sprint Archive:** https://gemini-sprints26hyd-1328.web.app  
**Orchestrator API (`vericall-orchestrator`):** https://vericall-orchestrator-tx2qyvlmwa-uc.a.run.app · **Sprint Archive:** https://vericall-orchestrator-zvkg5tsg6a-uc.a.run.app  
**Zero-Trust Math Verifier (`vericall-math-verifier`, Private IAM):** https://vericall-math-verifier-tx2qyvlmwa-uc.a.run.app · **Sprint Archive:** https://vericall-math-verifier-zvkg5tsg6a-uc.a.run.app

**MarginCall** is an institutional multi-agent forensic platform built on **Google Cloud** and **Google ADK 2.x** that cross-examines executive earnings-call and IPO roadshow audio against statutory financial filings (**SEC Form 10-Q / 10-K / 20-F**, **NSE/BSE SEBI LODR Regulation 33**, and **SEBI ICDR Draft Red Herring Prospectuses**). Every quantitative claim is reconciled in an isolated Zero-Trust **Cloud Run** Python `Decimal` (`ROUND_HALF_UP`) execution sandbox over **A2A**, cryptographically sealed with a reproducible **64-hex `SHA-256` proof digest**, checked for multi-quarter narrative drift via **BigQuery 768-dim `VECTOR_SEARCH`**, screened by **Google Cloud Model Armor** + **Cloud DLP**, and paired with a real-time **Gemini 3.8 Live** (`16kHz PCM → 24kHz PCM`) voice cross-examination copilot.

| Conformance & Production Gate | Verified Result | Source / Proof |
| :--- | :--- | :--- |
| **ADK 2.x Forensic Trap Recall** | **`100.00%`** (`17 / 17` traps caught · gate `>= 90%`) | [docs/EVAL_BENCHMARK_REPORT.md](docs/EVAL_BENCHMARK_REPORT.md) |
| **Control Claim Precision (`< 5 bps` guard)** | **`100.00%`** (`10 / 10` controls clean, `FP = 0` · gate `>= 95%`) | [docs/EVAL_BENCHMARK_REPORT.md](docs/EVAL_BENCHMARK_REPORT.md) |
| **Cryptographic `SHA-256` Proof Non-Repudiation** | **`22 / 22`** (`100%` verified via `verify_proof_hash`) | [docs/EVAL_BENCHMARK_REPORT.md](docs/EVAL_BENCHMARK_REPORT.md) |
| **Adversarial Injection & PDF Steganography** | **`4 / 4`** (`100%` blocked / sanitized before extraction) | `tests/level2_datasets_and_security/` |
| **Firestore Security Rules Audit** | **`5 / 5`** least-privilege score (`0` findings) | `tests/tools/audit_design_and_rules.py` |
| **Live Production Conformance (`UI + API + WCAG`)** | **`34 / 34 PASS`** (`0` console/HTTP/contrast/overflow defects) | Cloud Run + Firebase Hosting (`us-central1`) |

---

## Live Product Visual Tour

### 1. Live Regulatory Filings Newsroom & Wire (`IPO · 10-Q · 10-K · SEBI Reg 33`)
Real-time multi-jurisdiction regulatory wire indexing SEC EDGAR submissions, XBRL company facts, NSE/BSE Regulation 33 releases, and SEBI ICDR prospectuses with instant company briefs.

![Live Regulatory Filings Newsroom & Wire](docs/screenshots/01_live_editorial_newsroom_wire.png)

### 2. Guided 1-Question-at-a-Time Intake & 1-Click PDF + Audio Auto-Packager
Progressive intake workflow that resolves any public ticker or statutory bundle, auto-packages official PDF filings with executive earnings-call audio, and launches verification with zero manual file hunting.

![Guided Intake & 1-Click PDF + Audio Auto-Packager](docs/screenshots/02_grill_me_guided_intake_wizard.png)

### 3. Zero-Stale Live 6-Stage Cross-Examination Verification Studio (`MSFT`)
Clean, zero-stale streaming verification studio tracking Model Armor screening, parallel multimodal extraction, BigQuery `VECTOR_SEARCH` drift checks, and isolated Cloud Run A2A math execution in real time.

![Zero-Stale Live 6-Stage Cross-Examination Verification Studio](docs/screenshots/03_msft_live_verification_studio.png)

### 4. Full `SHA-256` Verified Proof Cards & Side-by-Side Proof Sheet (`MSFT`, `95/100` High Trust)
Cryptographically sealed `Decimal` (`ROUND_HALF_UP`) reconciliation cards paired with a full side-by-side statutory proof sheet, exact sandbox Python code, stdout, and 64-hex `SHA-256` non-repudiation digests.

![Full SHA-256 Verified Proof Cards & Side-by-Side Proof Sheet](docs/screenshots/04_msft_verified_sha256_proofs_and_sheet.png)

### 5. Contradiction Red-Flag Ledger, Acoustic Waveform Seek & `#page=N` Statutory PDF Sync (`HP Inc.`)
Synchronized multimodal evidence desk linking material basis-point and footnote contradictions directly to `wavesurfer.js` `[MM:SS]` vocal hedging timestamps and `#page=N` statutory PDF disclosures.

![Contradiction Red-Flag Ledger, Acoustic Waveform Seek & Statutory PDF Sync](docs/screenshots/05_contradiction_red_flags_and_pdf_sync.png)

### 6. Real-Time `gemini-3.8-live` Bidirectional Voice Cross-Examination Copilot
Low-latency `16kHz PCM → 24kHz PCM` spoken and text analyst interrogation grounded strictly on the sealed `AuditReport`, footnote citations, and verified `SHA-256` calculation proofs.

![Real-Time gemini-3.8-live Bidirectional Voice Cross-Examination Copilot](docs/screenshots/06_live_voice_copilot_drawer.png)

---

## Table of Contents

- [Live Product Visual Tour](#live-product-visual-tour)

1. [Why Institutional Analysts Need MarginCall](#1-why-institutional-analysts-need-margincall)
2. [System Architecture & Zero-Trust A2A Topology](#2-system-architecture--zero-trust-a2a-topology)
3. [Google Cloud & Gemini Multi-Model Matrix](#3-google-cloud--gemini-multi-model-matrix)
4. [Core Platform Capabilities](#4-core-platform-capabilities)
5. [Monorepo Architecture & Directory Layout](#5-monorepo-architecture--directory-layout)
6. [API, SSE, Range Media & WebSocket Reference](#6-api-sse-range-media--websocket-reference)
7. [Local Setup, Execution & Development Workflow](#7-local-setup-execution--development-workflow)
8. [Progressive Verification Ladder (`L0` → `L7`) & CI Gates](#8-progressive-verification-ladder-l0--l7--ci-gates)
9. [Cloud Deployment & BYOK Standby Failover](#9-cloud-deployment--byok-standby-failover)

---

## 1. Why Institutional Analysts Need MarginCall

Buy-side equity analysts, forensic accounting teams, and regulatory reviewers must reconcile 60–90 minute executive earnings calls and IPO roadshows against 100–400 page statutory disclosures within minutes of release. Conventional transcript-and-RAG pipelines fail in four systematic ways:

1. **Paralinguistic Blindness:** Text-only speech-to-text strips vocal micro-hesitations, pitch shifts, speech-rate spikes, and qualifier stacking at the exact moment an executive glosses over GAAP margin compression or supplier-financing obligations.
2. **Table, Scale & Footnote Collapse:** Chunked text retrieval loses multi-column header units (`$ in Millions` vs. `₹ in Lakhs` / `₹ in Crores`, `1 Crore = 100 Lakhs`), conflates **Standalone** vs. **Consolidated** statements, and misses off-balance-sheet footnote disclosures (*Note 12 / Note 14 Supplier Finance Obligations*, *Related-Party Unbilled Receivables*, *Unprovided Contingent Liabilities*).
3. **Stochastic Floating-Point & Ratio Hallucinations:** Free-form LLM arithmetic routinely miscomputes basis-point (`bps`) bridges, Days Inventory Outstanding (`DIO`), Days Sales Outstanding (`DSO`), and Free Cash Flow conversion, violating IEEE-754 precision.
4. **Indirect Prompt Injection & Zero Non-Repudiation:** Untrusted third-party PDFs can embed white-on-white (`1 1 1 rg` / `1 Tf`) or zero-width Unicode instructions, while compliance committees require deterministic, reproducible code proofs rather than unverified prose.

---

## 2. System Architecture & Zero-Trust A2A Topology

```mermaid
flowchart TB
    subgraph Client["Frontend — Option E v2 Halo Editorial Terminal (Firebase Hosting)"]
        UI["React 18 + Vite + TypeScript\n(G1 Paper · G2 Orbital · G3 Dark Nebula)"]
        Vault["Get Filings Search & Direct Download\n(10,000+ SEC EDGAR + Multi-Jurisdiction)"]
        Media["Synchronized Evidence Desk\n(wavesurfer.js v7 + #page=N PDF Viewer)"]
        VoiceUI["WebAudio Live Copilot\n(16kHz PCM Mic -> 24kHz PCM Playback)"]
    end

    subgraph ServiceA["Service A — vericall-orchestrator (Cloud Run · us-central1)"]
        Armor["Security Gate: Model Armor (vericall-shield)\n+ PDF Steganography Stripper + Cloud DLP"]
        subgraph ADKGraph["Google ADK 2.x Graph Workflow (Fan-Out -> JoinNode -> Bounded Loop)"]
            AA["audio_analyst\n(gemini-4-neon · Acoustic & Hedging)"]
            FE["filing_extractor\n(gemini-4-neon · Tables & Footnotes)"]
            HD["historical_drift\n(gemini-4-neon + BigQuery VECTOR_SEARCH)"]
            Join["JoinNode (extraction_barrier)"]
            A2AClient["RemoteA2aAgent + GoogleIdTokenAuth\n(OIDC JWT + W3C traceparent)"]
            Synth["synthesizer\n(gemini-4-carbon · Cross-Examination)"]
            Critic["critic\n(gemini-4-carbon · Bounded <=3 Loop)"]
        end
        LiveWS["Runner.run_live() + LiveRequestQueue\n(gemini-3.8-live · us-central1)"]
        Feed["Live Regulatory Feed\n(SEC EDGAR Submissions & XBRL CompanyFacts)"]
    end

    subgraph ServiceB["Service B — vericall-math-verifier (Private Cloud Run · --no-allow-unauthenticated)"]
        Coder["Stage 1: math_sandbox_coder\n(gemini-4-carbon + BuiltInCodeExecutor)"]
        Sealer["Stage 2: math_schema_sealer\n(gemini-4-neon · VerifiedMathBatch)"]
        Hash["Stage 3: seal_cryptographic_hashes\n(Decimal ROUND_HALF_UP + 64-hex SHA-256)"]
    end

    subgraph DataPlane["Google Cloud Data, Queue & Observability Plane"]
        FS[("Firestore Native\n(/audits + /feedback)")]
        GCS[("Cloud Storage Vault\n(HTTP 206 Range Media)")]
        BQ[("BigQuery quarterly_corpus\n(gemini-embedding-2 · 768-dim)")]
        Tasks["Cloud Tasks\n(vericall-heavy-audits)"]
        Trace["Cloud Trace\n(Distributed W3C Spans)"]
    end

    UI -->|"REST + SSE + Firebase JWT"| Armor
    Vault -->|"/api/feeds/search & /files/*"| Feed
    Media -->|"HTTP Range (206 Partial Content)"| GCS
    VoiceUI <-->|"WSS /api/audits/{id}/live"| LiveWS

    Armor --> AA & FE & HD
    HD <-->|"768-dim Cosine Search"| BQ
    AA & FE & HD --> Join --> A2AClient
    A2AClient ==>|"HTTPS A2A JSON-RPC (roles/run.invoker ONLY)"| Coder
    Coder --> Sealer --> Hash --> A2AClient
    A2AClient --> Synth --> Critic
    Critic -->|"refine (if rejected)"| Synth
    Critic -->|"approved -> SEALED"| FS
    ServiceA --> Tasks & Trace
    ServiceB --> Trace
```

### Zero-Trust Microservice Separation
- **`vericall-orchestrator` (Service A)** runs under `vericall-orchestrator-sa` and manages user authentication (Firebase Auth JWT), Model Armor / DLP screening, GCS media streaming, BigQuery retrieval, Firestore persistence, and the `gemini-3.8-live` voice session.
- **`vericall-math-verifier` (Service B)** is deployed with `--no-allow-unauthenticated` under `vericall-verifier-sa`, holding **zero** IAM permissions to Firestore, Cloud Storage, or BigQuery. Only `vericall-orchestrator-sa` holds `roles/run.invoker` on Service B, authenticating every A2A JSON-RPC call with a short-lived Google OIDC ID token and propagating W3C `traceparent` headers into a single distributed **Cloud Trace** waterfall.

---

## 3. Google Cloud & Gemini Multi-Model Matrix

| Capability Tier | Model Identifier | Location | Role in MarginCall | Engineering Rationale |
| :--- | :--- | :--- | :--- | :--- |
| **Parallel Multimodal Extraction** | `gemini-4-neon` | `global` | `audio_analyst`, `filing_extractor`, `historical_drift`, `math_schema_sealer` | High-throughput native audio prosody + dense multi-page financial PDF table parsing with implicit prefix caching. |
| **Forensic Cross-Examination & Code Synthesis** | `gemini-4-carbon` | `global` | `synthesizer`, `critic`, `math_sandbox_coder` (`BuiltInCodeExecutor`) | Deep multi-hop accounting reasoning across US-GAAP, Non-GAAP bridges, Ind-AS (`Lakhs`/`Crores`), and DRHP restatements. |
| **Bidirectional Voice Interrogation** | `gemini-3.8-live` | `us-central1` | Live Analyst Copilot (`WS /api/audits/{id}/live`) | Native low-latency `16kHz PCM` input to `24kHz PCM` spoken output via ADK `Runner.run_live()` grounded on sealed audit evidence. |
| **Multi-Speaker Call Synthesis** | `gemini-3.8-flash-tts` | `global` | Statutory Benchmark Audio Builder (`--live-tts`) | Generates multi-speaker (`CEO`, `CFO`, `MD`) earnings-call audio with controlled acoustic hedging markers. |
| **Historical Narrative Retrieval** | `gemini-embedding-2` | `global` | BigQuery `quarterly_corpus` Vector Index | `768`-dimensional (`output_dimensionality=768`) semantic vectors powering multi-quarter walkback and KPI-shift detection. |
| **Context Caching** | Gemini 4 Implicit + `gemini-3.8-flash` Explicit | `global` | Multi-pass Critique & Citation Pinning | Deterministic static instruction prefixes trigger automatic prefix caching, backed by optional 2-hour explicit context caches. |

---

## 4. Core Platform Capabilities

### 4.1 Real-Time Regulatory Data Feed & In-Website Filing Vault (`data.sec.gov` · NSE/BSE · SEBI ICDR)
- **Unified In-Website Filing Search (`Get Filings` Modal & `Cmd/Ctrl+K` Omnibar):** Queries verified multi-jurisdiction statutory bundles (**HP Inc. `HPQ`**, **Infosys Limited `INFY`**, **Fractal Analytics `FRACTAL`**, **Lattice Semiconductor `LSCC`**, **Dixon Technologies `DIXON`**, **Ather Energy `ATHER`**) alongside `10,000+` live **SEC EDGAR** public issuers (**`NVDA`**, **`AAPL`**, **`MSFT`**, **`GOOGL`**, **`AMZN`**, **`META`**, **`TSLA`**, **`AMD`**, **`JPM`**, and any CIK/ticker).
- **Direct Statutory File Download & One-Click Audit Attachment:** Users can download official PDF filings (`GET /api/feeds/files/pdf`) and executive call recordings (`GET /api/feeds/files/audio`) directly from the browser (`Content-Disposition: attachment`) or attach them into **Audit New Call** with one click.
- **Tag-Freshness & Period-Aligned SEC XBRL Engine (`live_regulatory_feed.py`):** Evaluates all candidate US-GAAP / IFRS XBRL concepts, selects the series with the newest filing `end` date (preventing retired legacy tags from shadowing current filings), buckets flow durations (`quarterly` `70–110d`, `annual` `340–385d`, `ytd` `165–300d`), and computes `Decimal` gross/operating margin basis-point deltas strictly across matching `(start, end)` periods.

### 4.2 Deterministic `Decimal` Math Sandbox & Cryptographic `SHA-256` Proofs
- Every numeric reconciliation runs inside Service B's 3-stage pipeline (`math_sandbox_coder` → `math_schema_sealer` → `seal_cryptographic_hashes`).
- Static AST enforcement (`tests/tools/ast_precision_linter.py`) bans IEEE-754 `float()` monetary arithmetic across `vericall_shared` and `math_verifier`, enforcing `decimal.Decimal` (`ROUND_HALF_UP`) and a `< 5 bps` materiality floor so immaterial rounding differences never trigger false positives.
- Stage 3 deterministically seals every `VerifiedMath` record with:
  ```text
  sha256_proof_hash = SHA-256(f"{pair_id}\n{python_code_executed.strip()}\n{sandbox_stdout.strip()}")
  ```
  Exposed directly in the UI's **Sandbox Proof Inspector** so reviewers can verify the exact Python script, stdout, and 64-hex digest.

### 4.3 Option E v2 Halo Editorial Terminal (`G1` · `G2` · `G3` Dark Nebula)
- **Three WCAG-Audited Institutional Themes:** Instant switching between **G1 Editorial Paper** (`#f6f4ef` / `#fffdf9`), **G2 Orbital Slate**, and **G3 Dark Nebula** with `tabular-nums` alignment across every financial table and delta stamp (`-86 bps vs claim`).
- **Synchronized Multimodal Evidence Desk:** Clicking any discrepancy card seeks the `wavesurfer.js` v7 acoustic waveform (with highlighted vocal hedging bands and speaker cues) to the exact `[MM:SS]` claim timestamp (`±0.6s`) while jumping the embedded statutory PDF viewer to `#page=N`.
- **Responsive Across Form Factors:** Verified zero horizontal overflow and zero sticky-dock scroll occlusion from `375×812` mobile viewports through `2560×1440` widescreen monitors.

### 4.4 Defense-in-Depth Security (`Model Armor` + `Cloud DLP` + `Firestore Rules`)
- **Indirect PDF Steganography & Prompt Injection Defense:** `extract_pdf_pages_and_forensics` detects hidden white-on-white PDF rendering operators (`1 1 1 rg`, `0 Tr`, microscopic font sizes) and zero-width Unicode characters, sanitizing adversarial directives and screening inputs through **Google Cloud Model Armor** (`vericall-shield`).
- **PII / MNPI Redaction:** **Google Cloud Sensitive Data Protection (DLP)** redacts sensitive identifiers prior to diagnostic logging.
- **Least-Privilege Data Access:** `frontend/firestore.rules` enforces read isolation (`is_showcase == true || resource.data.owner_uid == request.auth.uid`), blocks all client-side `/audits` writes (`allow create, update, delete: if false`), and enforces immutable, schema-bounded `/feedback/{feedbackId}` submissions.

---

## 5. Monorepo Architecture & Directory Layout

```text
MarginCall/
├── .github/
│   ├── workflows/
│   │   ├── ci.yml                         # 7-gate CI pipeline + optional live GCP conformance
│   │   └── deploy-failover-byok.yml       # Manual workflow_dispatch BYOK failover pipeline
│   ├── rulesets/                          # GitHub branch & tag protection ruleset definitions
│   ├── CODEOWNERS                         # Automatic @nithishkumar2022020 review assignment
│   └── mypy-ci.ini                        # Strict monorepo Mypy typecheck configuration
├── .githooks/                             # Local pre-commit (secrets/size/role), commit-msg & pre-push hooks
├── shared/                                # Shared Pydantic v2 contracts, Decimal coercion, SHA-256 & OTel
│   └── vericall_shared/
│       ├── schemas.py                     # AuditReport, DiscrepancyCard, VerifiedMath & stage schemas
│       ├── hashing.py                     # compute_proof_hash, verify_proof_hash & deterministic_id
│       └── otel.py                        # Cloud Trace exporter & W3C traceparent propagation
├── service_a_orchestrator/                # Service A: FastAPI + ADK 2.x Workflow + Live WS + Regulatory Feed
│   ├── Dockerfile                         # Multi-stage Python 3.12 non-root (10001:10001) container
│   └── orchestrator/
│       ├── main.py                        # REST, SSE, HTTP 206 Range media, Regulatory Feed & Live WS
│       ├── workflow.py                    # ADK 2.x Graph Workflow (Fan-Out -> JoinNode -> A2A -> Critic)
│       ├── live_regulatory_feed.py        # SEC EDGAR Submissions/XBRL feed, search & PDF synthesis
│       ├── live_interrogator.py           # gemini-3.8-live WebSocket bridge (16kHz -> 24kHz PCM)
│       ├── agents/                        # Audio, Filing, Drift, Synthesizer, Critic & A2A client
│       ├── security.py                    # Model Armor (vericall-shield) + PDF steganography + DLP
│       ├── bigquery_drift.py              # gemini-embedding-2 (768-dim) BigQuery VECTOR_SEARCH
│       ├── storage_and_cache.py           # GCS vault, HTTP Range builder & context caching
│       ├── firestore_repo.py              # Firestore Native + in-memory eval repository
│       └── tasks_worker.py                # Cloud Tasks heavy-audit asynchronous worker
├── service_b_verifier/                    # Service B: Private Zero-Trust A2A Math Verifier Microservice
│   ├── Dockerfile                         # Multi-stage Python 3.12 non-root (10001:10001) container
│   └── math_verifier/
│       ├── agent.py                       # 3-stage ADK Workflow: SandboxCoder -> SchemaSealer -> SHA-256
│       ├── prompts.py                     # US-GAAP / Non-GAAP / Ind-AS / DRHP Decimal instructions
│       └── server.py                      # ADK to_a2a() JSON-RPC server + Agent Cards + /verify-batch
├── frontend/                              # React 18 + TypeScript + Vite Option E v2 Halo Terminal
│   ├── firebase.json                      # Firebase Hosting (/api/** -> Cloud Run) + Security Headers
│   ├── firestore.rules                    # Least-privilege Firestore Security Rules (audited 5/5)
│   └── src/
│       ├── components/                    # Header, FilingVaultSearchModal, Cards, Waveform, PDF, Copilot
│       ├── hooks/                         # useAuditPipeline (SSE + Firestore) & useLiveInterrogator
│       └── styles/editorial-sheet.css     # G1 Paper, G2 Orbital & G3 Dark Nebula design tokens
├── datasets/                              # Deterministic statutory PDFs, call audio & ground-truth proofs
│   ├── manifest.json                      # Canonical registry across US_10Q, SEBI_LODR & IPO_DRHP
│   ├── showcase_seed_snapshot.json        # Sealed production showcase reports with 11 SHA-256 digests
│   ├── showcase_media/                    # Production statutory PDFs + full 2-minute call MP3s
│   └── build_datasets.py                  # Offline SHA-256/PDF/WAV verifier & optional --live-tts builder
├── infra/                                 # Idempotent GCP bootstrap, BigQuery DDL, Model Armor & Cloud Build
├── scripts/                               # Eval scorecard generator & BYOK standby project bootstrap
├── docs/
│   ├── screenshots/                       # Live production visual tour snapshots (00..06)
│   ├── EVAL_BENCHMARK_REPORT.md           # Reproducible 20-case ADK & 22-digest SHA-256 benchmark report
│   └── FAILOVER_BYOK_DEPLOY.md            # Zero-downtime GEMINI_API_KEY failover deployment guide
├── tests/                                 # L0-L7 progressive verification suites + AST/Design/Rules linters
├── DESIGN.json                            # Canonical Editorial Sheet v2 design token contract
├── DECISIONS.md                           # Architecture Decision Records (ADR-001 through ADR-004)
├── AGENTS.md                              # Two-agent governance, branch protection & checkpoint rules
└── Makefile                               # Unified test, lint, typecheck, eval & frontend targets
```

---

## 6. API, SSE, Range Media & WebSocket Reference

### Service A (`vericall-orchestrator`)

| Method & Path | Auth | Description |
| :--- | :--- | :--- |
| `GET /api/healthz` | Public | Service A health, active Gemini mode, and configuration status. |
| `GET /api/feeds/search?q=<query>&limit=15` | Public | Unified typeahead across multi-jurisdiction statutory bundles and `10,000+` SEC EDGAR issuers. |
| `GET /api/feeds/company-brief?q=<query>` | Public | Instant company-level latest statutory filing brief, `Decimal` XBRL metrics, recent filings, and report news. |
| `GET /api/feeds/news?category=<cat>&q=<query>` | Public | Strictly filtered regulatory newsroom wire (`ALL`, `QUARTERLY`, `ANNUAL`, `IPO`, `SURROUNDING_NEWS`). |
| `GET /api/feeds/auto-prepare?q=<query>` | Public | Zero-touch or progressive Grill-Me intake plan for 1-click PDF + call audio download and analysis. |
| `GET /api/feeds/files/auto-audio?ticker=<T>` | Public | Deterministic `16 kHz` `16-bit` mono RIFF `WAVE` executive speech-cadence call clip synthesis. |
| `GET /api/feeds/files/pdf?item_id=<id>` | Public | Direct statutory PDF download (`registry:<slug>` or live `sec:<TICKER>`, `Content-Disposition: attachment`). |
| `GET /api/feeds/files/audio?item_id=<id>` | Public | Direct earnings-call / roadshow audio download (`audio/mpeg` or `audio/wav`). |
| `GET /api/feeds/sec-edgar/lookup?ticker=<T>` | Public | Live SEC EDGAR filing metadata + period-aligned `Decimal` XBRL metrics and `bps` deltas. |
| `GET /api/feeds/live-tape` | Public | Active multi-jurisdiction registry tape (`HPQ`, `INFY`, `FRACTAL`). |
| `GET /api/audits` | Optional Bearer | Returns public showcase audits plus private audits owned by `request.auth.uid`. |
| `GET /api/audits/{audit_id}` | Owner / Showcase | Full `AuditReport` JSON (`401` unauthenticated, `403` cross-tenant on private audits). |
| `POST /api/audits/run` | Firebase Bearer | Executes or queues (`async=true`) a full 7-stage forensic audit (supports multipart PDF/audio upload or `use_live_sec_feed=true`). |
| `GET /api/audits/{audit_id}/stream` | Owner / Showcase | Server-Sent Events (`text/event-stream`) streaming real-time `SECURITY_SCREEN → ... → SEALED` stages. |
| `GET /api/audits/{audit_id}/media/{pdf\|audio}` | Owner / Showcase | RFC 9110 `Range`-enabled (`206 Partial Content` / `416`) media vault streaming. |
| `POST /api/audits/{audit_id}/feedback` | Firebase Bearer | Records reviewer verification tags (`verified`, `escalate`, `false_positive`) to Firestore. |
| `WS /api/audits/{audit_id}/live?token=<jwt>` | Firebase JWT | Bidirectional `gemini-3.8-live` voice & text interrogation grounded on the sealed `AuditReport`. |

### Service B (`vericall-math-verifier` — Private Cloud Run)

| Method & Path | Auth | Description |
| :--- | :--- | :--- |
| `POST /a2a/math_verifier` | Cloud Run OIDC (`roles/run.invoker`) | ADK 2.x `to_a2a()` JSON-RPC endpoint executing Python `Decimal` verification + `SHA-256` sealing. |
| `GET /.well-known/agent-card.json` | Cloud Run OIDC (`roles/run.invoker`) | Canonical A2A 1.x Agent Card discovery metadata. |
| `POST /verify-batch` | Cloud Run OIDC (`roles/run.invoker`) | Typed `VerifiedMathBatch` REST verification endpoint with W3C `traceparent` extraction. |

---

## 7. Local Setup, Execution & Development Workflow

### Prerequisites
- **Python `3.12`** + [**`uv`**](https://docs.astral.sh/uv/) (`>= 0.5`)
- **Node.js `22+`** + `npm`
- **Google Cloud SDK (`gcloud`)** authenticated via Application Default Credentials (`gcloud auth application-default login`) for live Gemini / GCP calls, or run offline deterministic suites with `ADK_EVAL_MODE=true`.

### 1. Install Git Hooks & Verify Datasets
```bash
make install-hooks
make verify-datasets
```

### 2. Run Service B (`vericall-math-verifier` on `:8081`)
```bash
cd service_b_verifier
uv sync
uv run --python 3.12 uvicorn math_verifier.server:app --host 127.0.0.1 --port 8081
```

### 3. Run Service A (`vericall-orchestrator` on `:8080`)
```bash
cd service_a_orchestrator
uv sync
GOOGLE_CLOUD_PROJECT=gemini-sprints26hyd-1328 \
GOOGLE_CLOUD_LOCATION=global \
GOOGLE_GENAI_USE_ENTERPRISE=true \
MATH_VERIFIER_A2A_URL=http://127.0.0.1:8081 \
uv run --python 3.12 uvicorn orchestrator.main:app --host 127.0.0.1 --port 8080
```

### 4. Run the Frontend Terminal (`:5173`)
```bash
cd frontend
npm ci
npm run dev
```

---

## 8. Progressive Verification Ladder (`L0` → `L7`) & CI Gates

Every Pull Request into `develop` and `main` must pass all **7 required GitHub Actions gates** in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) (`branch-and-boundary-policy`, `harness-self-check`, `python-quality-and-decimal-guard`, `unit-and-contract-coverage`, `frontend-and-rules-audit`, `infra-and-container-lint`, `monorepo-completeness-gate`):

```bash
# Run full monorepo unit, contract, ADK eval, dataset, and frontend build checks
make test-all

# Run Ruff, Mypy, Decimal AST linter, fixture integrity, DESIGN.json & Firestore rules audit
make harness-self-check

# Verify 20-case ADK conformance & 22/22 SHA-256 proof ledger
python3 scripts/generate_eval_scorecard.py --check
```

| Level | Make Target | Test Suite Path | Core Contract Verified |
| :--- | :--- | :--- | :--- |
| **`L0`** | `make test-l0` | `tests/level0_foundation/` | `[MM:SS]` timestamp bounds, `Lakhs`↔`Crores` normalization, `CoercedDecimal` NaN/Inf/bool rejection, 64-hex `SHA-256` & `deterministic_id`. |
| **`L1`** | `make test-l1` | `tests/level1_verifier/` | Service B `Decimal` (`ROUND_HALF_UP`) bps/DIO/bridge math, Stage 3 hash sealing, A2A `agent-card.json` & W3C `traceparent`. |
| **`L2`** | `make test-l2` | `tests/level2_datasets_and_security/` | Statutory PDF forensics (white-on-white injection stripping), Model Armor `vericall-shield`, Cloud DLP redaction & BigQuery 768-dim search. |
| **`L3`** | `make test-l3` | `tests/level3_adk_evals/` | `20` forensic & adversarial ADK eval cases (`Recall = 1.00`, `Precision = 1.00`, `< 5 bps` guard, bounded critic loop). |
| **`L4`** | `make test-l4` | `tests/level4_streaming_and_live/` | Monotonic SSE stage replay, RFC 9110 `Range` (`206`/`416`) streaming, and `gemini-3.8-live` `16kHz → 24kHz` WebSocket protocol. |
| **`L5`** | `make test-l5` | `tests/e2e_ui/` | Headless Chromium Playwright E2E across waveform seeking, `#page=N` PDF sync, `Get Filings` search/download/attach & `firestore.rules`. |
| **`L6`** | `make test-l6` | `tests/level6_gcp_perimeter/` | Cloud Run Zero-Trust (`401`/`403` unauthenticated Service B rejection) & distributed Cloud Trace spans across Service A and Service B. |
| **`L7`** | `make test-l7` | `tests/level7_resilience/` | Malformed payload fuzzing, cross-tenant isolation, `G1`/`G2`/`G3` WCAG contrast & `375px–2560px` viewport stress testing. |

---

## 9. Cloud Deployment & BYOK Standby Failover

### Primary Google Cloud Deployment (`Vertex AI / Gemini Enterprise`)
1. **Provision GCP Infrastructure & Zero-Trust IAM:** [`infra/bootstrap_gcp.sh`](infra/bootstrap_gcp.sh) and [`infra/model_armor_setup.sh`](infra/model_armor_setup.sh) configure Artifact Registry, GCS Vault CORS, Firestore Native, BigQuery `quarterly_corpus` (`infra/bigquery_schema.sql`), Cloud Tasks, Model Armor (`vericall-shield`), and least-privilege service accounts.
2. **Build & Deploy Containers:** [`infra/cloudbuild.yaml`](infra/cloudbuild.yaml) builds `vericall-math-verifier` (`--no-allow-unauthenticated`) and `vericall-orchestrator` on Cloud Run (`us-central1`), followed by `firebase deploy --only hosting,firestore:rules`.

### Standby BYOK (`GEMINI_API_KEY`) Failover Pipeline
When migrating to a standalone Google Cloud account or personal Gemini API key after sprint credits expire, [`.github/workflows/deploy-failover-byok.yml`](.github/workflows/deploy-failover-byok.yml) provides a manual-only (`workflow_dispatch`, gated by `confirm_failover == "SWITCHOVER"` or `dry_run == true`) full-stack failover deployment backed by the `failover-byok` GitHub Environment. See [**`docs/FAILOVER_BYOK_DEPLOY.md`**](docs/FAILOVER_BYOK_DEPLOY.md) for one-command secret provisioning (`scripts/setup_github_byok_secrets.sh`) and bootstrap instructions (`scripts/bootstrap_byok_project.py`).

### Governance & Reference Documents
- **Forensic Evaluation & SHA-256 Proof Ledger:** [docs/EVAL_BENCHMARK_REPORT.md](docs/EVAL_BENCHMARK_REPORT.md)
- **Standby BYOK Failover Runbook:** [docs/FAILOVER_BYOK_DEPLOY.md](docs/FAILOVER_BYOK_DEPLOY.md)
- **Architecture Decision Records (`ADR-001`–`ADR-004`):** [DECISIONS.md](DECISIONS.md)
- **Two-Agent Governance & Branch Rulesets:** [AGENTS.md](AGENTS.md)
