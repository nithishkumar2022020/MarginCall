# MarginCall — Institutional Forensic Filing & Earnings Audit Terminal

**Live Production Terminal:** https://gemini-sprints26hyd-1328.web.app

**MarginCall** reconciles executive earnings-call and roadshow audio against statutory financial filings (**SEC Form 10-Q / 10-K**, **NSE/BSE SEBI LODR Regulation 33**, and **SEBI ICDR IPO DRHPs**) using a Zero-Trust Google ADK 2.x multi-agent architecture, deterministic Python `Decimal` + `SHA-256` math sandbox verification over A2A, BigQuery multi-quarter narrative drift search, Model Armor prompt-injection screening, and a real-time **Gemini 3.8 Live** (`16kHz PCM → 24kHz PCM`) voice cross-examination copilot.

---

## Production Stack (`gemini-sprints26hyd-1328` · `us-central1`)

- **Frontend (`frontend/`)**: React 19 + Vite + TypeScript **Editorial Sheet (`theme-paper`)** terminal hosted on **Firebase Hosting** (`https://gemini-sprints26hyd-1328.web.app`), synchronized via `wavesurfer.js` v7 vocal hedging bands, embedded `#page=N` statutory PDF citations, and real-time Firestore `onSnapshot` listeners.
- **Service A (`service_a_orchestrator/`)**: FastAPI + **Google ADK 2.17** Graph `Workflow` (`3x gemini-4-neon` parallel fan-out → `JoinNode` → OIDC `RemoteA2aAgent` → bounded `gemini-4-carbon` Synthesizer/Critic loop) + `gemini-3.8-live` WebSocket copilot + live **SEC EDGAR XBRL Regulatory Feed** on **Cloud Run**.
- **Service B (`service_b_verifier/`)**: Private IAM-locked (`--no-allow-unauthenticated`) **Cloud Run** A2A microservice running `gemini-4-carbon` + `BuiltInCodeExecutor()` (`decimal.Decimal` `ROUND_HALF_UP` + 64-hex `SHA-256` proof sealing).
- **Data & Security Plane**: Firestore Native, Cloud Storage (`Range` media vault), BigQuery (`quarterly_corpus` + `gemini-embedding-2` 768-dim vectors), Cloud Tasks, Model Armor (`vericall-shield`), and Cloud DLP.

---

## Real-Time Public Regulatory Data Feed & In-Website Filing Search (`data.sec.gov` · NSE/BSE · SEBI ICDR)

MarginCall ingests live public corporate disclosures directly from official regulatory registries using exact Python `Decimal` (`ROUND_HALF_UP`) arithmetic and provides in-browser search, direct download, and one-click audit attachment:

1. **`GET /api/feeds/search?q=<company_or_ticker>&limit=15`** — Unified typeahead search across verified multi-jurisdiction statutory bundles (`HPQ`, `INFY`, `FRACTAL`, `LSCC`, `DIXON`, `ATHER`) and all `10,000+` live SEC EDGAR public issuers (`NVDA`, `AAPL`, `MSFT`, `GOOGL`, `AMZN`, `META`, `TSLA`, `AMD`, `JPM`, and full `sec.gov` CIK/ticker directory), powering the in-website **Get Filings** modal.
2. **`GET /api/feeds/files/pdf?item_id=...` & `GET /api/feeds/files/audio?item_id=...`** — Direct in-browser download (`Content-Disposition: attachment`) and one-click audit attachment of official statutory PDFs (both verified multi-jurisdiction bundles `registry:<slug>` and on-demand synthesized `sec:<TICKER>` SEC EDGAR XBRL filings) and executive earnings-call / roadshow recordings (`audio/mpeg` & `audio/wav`).
3. **`GET /api/feeds/sec-edgar/lookup?ticker=HPQ`** — Queries SEC EDGAR Submissions (`data.sec.gov/submissions/CIK{cik10}.json`) and XBRL CompanyFacts (`data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json`) for any public US or ADR issuer (`HPQ`, `NVDA`, `AAPL`, `MSFT`, `INFY`, or full SEC ticker directory), returning latest periodic filing metadata (`10-Q`, `10-K`, `20-F`, `6-K`, CIK, Accession Number, official `sec.gov/Archives/edgar/...` URL) and `Decimal`-verified US-GAAP revenue, gross margin bps, operating income, inventory, and operating cash flow deltas.
4. **`GET /api/feeds/live-tape`** — Exposes active statutory registry metadata across **SEC EDGAR XBRL** (`HP Inc.`, CIK `0000047217`), **NSE/BSE SEBI LODR Regulation 33** (`Infosys Limited`, CIN `L85110KA1981PLC013115`), and **SEBI ICDR Restated DRHP** (`Fractal Analytics Limited`, CIN `U72900MH2000PLC125369`).
5. **`POST /api/audits/run` (`use_live_sec_feed=true`)** — Pulls the issuer's live SEC EDGAR XBRL filing on demand, synthesizes an indexed statutory filing document when no custom PDF is uploaded, and executes the full 7-stage ADK forensic audit pipeline with cryptographic `SHA-256` non-repudiation proofs.

---

## Benchmarks, Verification & Operations Documentation

- **Forensic Evaluation & Cryptographic Benchmark Report:** [docs/EVAL_BENCHMARK_REPORT.md](docs/EVAL_BENCHMARK_REPORT.md) (`Recall >= 0.90`, `Precision >= 0.95`, `100%` SHA-256 proof non-repudiation across live statutory disclosures and adversarial traps)
- **BYOK (`GEMINI_API_KEY`) Standby & Failover Deployment Runbook:** [docs/FAILOVER_BYOK_DEPLOY.md](docs/FAILOVER_BYOK_DEPLOY.md)
- **Architecture & CI/CD Governance Decisions:** [DECISIONS.md](DECISIONS.md) · [AGENTS.md](AGENTS.md)

## Quick Commands

```bash
make test-all          # Run shared, datasets, Service B, Service A, ADK evals, and frontend build
make harness-self-check # Run Ruff, Mypy, Decimal AST guard, DESIGN.json & Firestore rules audit
make build-frontend    # Typecheck and build the MarginCall Editorial Sheet SPA
python3 scripts/generate_eval_scorecard.py --check
```
