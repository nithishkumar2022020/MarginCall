# PLAN.md — MarginCall Production Engineering Roadmap (Checkpointed L0 → L7)

## Engineering Philosophy & Checkpoint Protocol
1. **Production-First, Zero Stubs:** Every stage builds real, typed, tested infrastructure on Google Cloud (`gemini-sprints26hyd-1328`, primary region `us-central1`, Gemini Enterprise `global` endpoint)—zero mock regex parsers or hardcoded demo payloads.
2. **Strict Checkpoint Gates (`ckpt-L0` → `ckpt-L7`):** Each checkpoint gate runs its verification suite before tagging. Regressions at level $N$ can be inspected or rolled back cleanly against `ckpt-L{N-1}`.
3. **Verified Dec 2026 Google Cloud Stack:**
   * **SDKs:** `google-adk[a2a,gcp,otel-gcp]>=2.15.0`, `a2a-sdk[http-server]>=1.3.1`, `google-genai>=3.8.0,<4` (`GOOGLE_GENAI_USE_ENTERPRISE=true`, `GOOGLE_CLOUD_PROJECT=gemini-sprints26hyd-1328`, `GOOGLE_CLOUD_LOCATION=global`).
   * **Models:** `gemini-4-neon`, `gemini-4-carbon`, `gemini-3.8-live` (`us-central1`, 16kHz PCM in / 24kHz PCM out via ADK `Runner.run_live()`), `gemini-3.8-flash-tts` (multi-speaker forensic audio), `gemini-embedding-2` (768-dim BigQuery vector search), Gemini 4 implicit prefix caching + optional `gemini-3.8-flash` explicit context cache.
   * **Platform & Security:** Cloud Run Zero-Trust IAM (`--no-allow-unauthenticated` on Service B with `roles/run.invoker` restricted to `vericall-orchestrator-sa`), `BuiltInCodeExecutor`, Cloud Tasks (`vericall-heavy-audits`), GCS (`gemini-sprints26hyd-1328-vericall-vault`), Firestore Native, BigQuery (`vericall_warehouse.quarterly_corpus`), Model Armor (`vericall-shield`), Cloud DLP, Cloud Trace (OpenTelemetry W3C `traceparent`), Firebase Auth, and Firebase Hosting (**Editorial Sheet** `v2` / `theme-paper`).

---

## Target Monorepo Layout

```text
VeriCall/
├── RESEARCH.md                           # Verified Dec 2026 architecture, model matrix & constraints
├── PLAN.md                               # L0 -> L7 checkpointed roadmap & monorepo topology
├── DESIGN.json                           # Editorial Sheet (v2, theme-paper) design contract & tokens
├── .python-version                       # Pinned Python 3.12 runtime
├── .gitignore                            # Clean Python, Node, build & local credential exclusions
├── Makefile                              # Unified test, eval, dataset, frontend & showcase targets
├── shared/                               # vericall-shared package installed in Service A, Service B & tests
│   ├── pyproject.toml
│   ├── vericall_shared/
│   │   ├── __init__.py
│   │   ├── schemas.py                    # Canonical Pydantic v2 contracts & Decimal coercion/serialization
│   │   ├── hashing.py                    # deterministic_id (ADK_EVAL_MODE) & SHA-256 compute_proof_hash
│   │   └── otel.py                       # Cloud Trace exporter + W3C traceparent inject/extract helpers
│   └── tests/
│       └── test_schemas_and_hashing.py   # Unit suite covering schemas, Decimal edge cases, SHA-256 & OTel
├── infra/
│   ├── bootstrap_gcp.sh                  # Idempotent GCP API, zero-trust SA, GCS, Firestore, Tasks & BQ setup
│   ├── model_armor_setup.sh              # Provisions Model Armor template (vericall-shield) in us-central1
│   ├── bigquery_schema.sql               # DDL for vericall_warehouse.quarterly_corpus (768-dim embeddings)
│   ├── cloudbuild.yaml                   # Container build & Cloud Run deployment pipeline
│   └── infra_manifest.json               # Non-secret provisioned resource IDs & Firebase Web config
├── datasets/
│   ├── build_datasets.py                 # Builder & --verify validator for PDFs, TTS audio & Decimal math
│   ├── manifest.json                     # Canonical index of US_10Q, SEBI_LODR & IPO_DRHP bundles
│   ├── us_10q_sample/                    # SEC EDGAR 10-Q PDF + gemini-3.8-flash-tts audio + Q1/Q2 JSONL
│   ├── india_sebi_sample/                # SEBI LODR Ind-AS PDF (INR Crores) + concall TTS audio + history
│   └── ipo_drhp_sample/                  # IPO DRHP Restated Financials PDF + roadshow TTS audio + history
├── service_b_verifier/                   # Zero-Trust Risk & Compliance Math Microservice (Private Cloud Run)
│   ├── pyproject.toml
│   ├── Dockerfile
│   ├── math_verifier/
│   │   ├── __init__.py
│   │   ├── prompts.py                    # Forensic financial math & GAAP/Ind-AS ratio instructions
│   │   ├── agent.py                      # ADK 2.x Workflow: SandboxCoder -> SchemaSealer -> SHA-256 Sealer
│   │   └── server.py                     # to_a2a() ASGI app + agent-card routes + /verify-batch + /healthz
│   └── tests/
│       └── test_verifier_a2a.py          # End-to-end A2A JSON-RPC, Decimal bps math & SHA-256 proof tests
├── service_a_orchestrator/               # Multimodal Audit Engine, Live Copilot & API Gateway (Cloud Run)
│   ├── pyproject.toml
│   ├── Dockerfile
│   ├── orchestrator/
│   │   ├── __init__.py
│   │   ├── config.py                     # Typed pydantic-settings for GCP, Gemini Enterprise & A2A endpoints
│   │   ├── auth.py                       # GoogleIdTokenAuth (OIDC + traceparent) & Firebase JWT verification
│   │   ├── security.py                   # Model Armor prompt-injection screening + Cloud DLP PII redaction
│   │   ├── storage_and_cache.py          # GCS vault upload, Range media streaming & prefix/explicit caching
│   │   ├── firestore_repo.py             # Firestore persistence for AuditReport, stage events & feedback
│   │   ├── bigquery_drift.py             # gemini-embedding-2 (768-dim) seeding & BigQuery VECTOR_SEARCH
│   │   ├── agents/
│   │   │   ├── audio_analyst.py          # gemini-4-neon acoustic & paralinguistic claim extractor
│   │   │   ├── filing_extractor.py       # gemini-4-neon statutory table, unit & footnote risk extractor
│   │   │   ├── historical_drift.py       # gemini-4-neon + BigQuery multi-quarter narrative drift detector
│   │   │   ├── remote_math.py            # Authenticated A2A client / RemoteA2aAgent to Service B
│   │   │   ├── synthesizer.py            # gemini-4-carbon forensic cross-examination synthesizer
│   │   │   └── critic.py                 # gemini-4-carbon zero-tolerance compliance critic
│   │   ├── workflow.py                   # ADK 2.x Graph Workflow (3x Fan-Out -> JoinNode -> A2A -> Critic Loop)
│   │   ├── live_interrogator.py          # WS bridge to gemini-3.8-live (Runner.run_live, 16kHz -> 24kHz PCM)
│   │   ├── tasks_worker.py               # Cloud Tasks handler for heavy 400-page DRHP audits
│   │   ├── seed_showcase.py              # CLI runner seeding BQ + GCS + Firestore showcase AuditReports
│   │   └── main.py                       # FastAPI REST, SSE (/stream), Range media, feedback & Live WS
│   └── tests/
│       ├── test_security_model_armor.py
│       ├── test_workflow_unit.py
│       └── evals/
│           ├── eval_config.json
│           ├── golden_discrepancies.evalset.json
│           └── test_eval_conformance.py  # ADK_EVAL_MODE=true benchmark (recall >= 0.90, precision >= 0.95)
└── frontend/                             # Editorial Sheet (v2, theme-paper) Institutional Audit Terminal
    ├── package.json
    ├── firebase.json                     # Firebase Hosting (/api/** -> Cloud Run) + Firestore rules
    ├── .firebaserc
    ├── firestore.rules                   # Authored & audited least-privilege Firestore security rules
    └── src/
        ├── App.tsx
        ├── lib/firebase.ts               # Anonymous + Google Sign-In & live Firestore onSnapshot listener
        ├── types/vericall.ts             # Exact TypeScript mirror of vericall_shared/schemas.py
        ├── hooks/
        │   ├── useAuditPipeline.ts       # Dual SSE + Firestore real-time state synchronization
        │   └── useLiveInterrogator.ts    # WebAudio 16kHz PCM mic capture + 24kHz PCM playback over Live WS
        └── components/
            ├── InstitutionalHeader.tsx
            ├── PipelineGraphStepper.tsx
            ├── ExecutiveCredibilityDial.tsx
            ├── WaveformAcousticPane.tsx
            ├── DiscrepancyCardList.tsx
            ├── PdfDeepViewer.tsx
            ├── SandboxProofInspector.tsx
            ├── HistoricalDriftTimeline.tsx
            └── LiveVoiceCopilotDrawer.tsx
```

---

## Checkpoint Verification Gates (`ckpt-L0` → `ckpt-L7`)

| Checkpoint | Scope | Verification Gate |
|---|---|---|
| **`ckpt-L0`** | Root specs (`RESEARCH.md`, `PLAN.md`, `DESIGN.json`), `Makefile`, `shared/` | `cd shared && uv run --python 3.12 pytest -v` (100% green) |
| **`ckpt-L1`** | GCP/Firebase IaC (`infra/`) + Real Statutory & TTS Datasets (`datasets/`) | `uv run --python 3.12 python datasets/build_datasets.py --verify` + valid `infra/infra_manifest.json` |
| **`ckpt-L2`** | Zero-Trust Math Verifier (`service_b_verifier/`) | `cd service_b_verifier && uv run --python 3.12 pytest -v` (live Gemini + A2A JSON-RPC + SHA-256 proofs) |
| **`ckpt-L3`** | Multimodal Orchestrator, Model Armor/DLP & Live Copilot (`service_a_orchestrator/`) | `cd service_a_orchestrator && uv run --python 3.12 pytest -v` |
| **`ckpt-L4`** | Conformance Benchmark (`tests/evals/`) | `cd service_a_orchestrator && ADK_EVAL_MODE=true uv run --python 3.12 pytest -v tests/evals/` (`recall >= 0.90`, `precision >= 0.95`) |
| **`ckpt-L5`** | Editorial Sheet Frontend & Firestore Security Rules (`frontend/`) | Firestore rules audit + `cd frontend && npm run typecheck && npm run build` |
| **`ckpt-L6`** | Cloud Run Zero-Trust Deployment + Firebase Hosting | Service B unauthenticated HTTP `403` verified; Service A OIDC A2A + Firebase Hosting live |
| **`ckpt-L7`** | Live Showcase Seeding & Browser E2E Verification | `US_10Q`, `SEBI_LODR`, `IPO_DRHP` seeded in live Firestore/GCS/BQ + E2E UI verification on `https://gemini-sprints26hyd-1328.web.app` |
