# MarginCall — Institutional Forensic Filing & Earnings Audit Terminal

**Live Production Terminal:** https://margincall.web.app

**MarginCall** reconciles executive earnings-call and roadshow audio against statutory financial filings (**SEC Form 10-Q**, **SEBI LODR Regulation 33**, and **SEBI IPO DRHPs**) using a Zero-Trust Google ADK 2.x multi-agent architecture, deterministic Python `Decimal` + SHA-256 math sandbox verification over A2A, BigQuery multi-quarter narrative drift search, Model Armor prompt-injection screening, and a real-time **Gemini 3.8 Live** (`16kHz PCM → 24kHz PCM`) voice cross-examination copilot.

## Production Stack (`gemini-sprints26hyd-1328` · `us-central1`)
- **Frontend (`frontend/`)**: React 19 + Vite + TypeScript **Editorial Sheet (`theme-paper`)** terminal hosted on **Firebase Hosting** (`https://margincall.web.app`), synchronized via `wavesurfer.js` v7 vocal hedging bands, embedded `#page=N` PDF citations, and real-time Firestore `onSnapshot` listeners.
- **Service A (`service_a_orchestrator/`)**: FastAPI + **Google ADK 2.17** Graph `Workflow` (`3x gemini-4-neon` parallel fan-out → `JoinNode` → OIDC `RemoteA2aAgent` → bounded `gemini-4-carbon` Synthesizer/Critic loop) + `gemini-3.8-live` WebSocket copilot on **Cloud Run**.
- **Service B (`service_b_verifier/`)**: Private IAM-locked (`--no-allow-unauthenticated`) **Cloud Run** A2A microservice running `gemini-4-carbon` + `BuiltInCodeExecutor()` (`decimal.Decimal` + `SHA-256` proof sealing).
- **Data & Security Plane**: Firestore Native, Cloud Storage (`Range` media vault), BigQuery (`quarterly_corpus` + `gemini-embedding-2` 768-dim vectors), Cloud Tasks, Model Armor (`vericall-shield`), and Cloud DLP.

## Quick Commands
```bash
make test-all        # Run shared, datasets, Service B, Service A, ADK evals, and frontend build
make build-frontend  # Typecheck and build the MarginCall Editorial Sheet SPA
```
