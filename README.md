# VeriCall — Institutional Multimodal Earnings & Statutory Filing Forensic Terminal

**VeriCall** cross-examines live or recorded executive earnings calls, IPO roadshows, and analyst concalls against statutory filings (**SEC Form 10-Q**, **NSE/BSE SEBI Regulation 33 Ind-AS**, and **SEBI IPO DRHP Restated Financials**), multi-quarter historical transcripts in **BigQuery**, and an isolated **Zero-Trust Python `Decimal` Sandbox** (`vericall-math-verifier`) sealed with **SHA-256** non-repudiation proofs.

---

## Architecture & Verified Stack (`gemini-sprints26hyd-1328`)

| Layer | Component | Stack & Guarantees |
|---|---|---|
| **Shared Contracts** | `shared/vericall_shared/` | Pydantic v2 schemas, `CoercedDecimal`, `[MM:SS]` & INR `Lakhs`↔`Crores` contracts, `deterministic_id` (`ADK_EVAL_MODE`), 64-hex `compute_proof_hash`, W3C `traceparent` |
| **Service A (Orchestrator)** | `service_a_orchestrator/` | ADK Python 2.x Graph `Workflow` (`gemini-4-neon` 3-way fan-out -> barrier -> A2A math -> `gemini-4-carbon` synthesizer & bounded critic loop), Model Armor (`vericall-shield`), Cloud DLP, SSE `/stream`, HTTP `Range` (`206`), `gemini-3.8-live` (`16kHz -> 24kHz` PCM WebSocket) |
| **Service B (Math Verifier)** | `service_b_verifier/` | Private Cloud Run (`--no-allow-unauthenticated`, `roles/run.invoker` limited to Service A SA), `a2a-sdk>=1.3.1` JSON-RPC + protobuf `AgentCard`, `BuiltInCodeExecutor` `decimal.Decimal` (`ROUND_HALF_UP`), Stage 3 `seal_cryptographic_hashes` |
| **Frontend Terminal** | `frontend/` | React 18 + TypeScript + Vite + `wavesurfer.js` v7 on **Editorial Sheet (`v2`, `theme-paper`)** (`#f6f4ef` canvas, `#fffdf9` cards, `tabular-nums`) + least-privilege `firestore.rules` |
| **Gatekeeper Harness** | `datasets/`, `tests/`, `.github/`, `.githooks/` | Public-data grounded golden fixtures, L0–L6 adversarial verification suites, AST `Decimal` precision guard, Firestore rules red-team auditor, hard-blocking GitHub Actions & Repository Rulesets |

---

## Adversarial Two-Agent Git Flow & Worktree Setup

VeriCall separates **implementation** from **verification** to eliminate self-grading bias:

1. **IDE Builder Workspace (`/Users/nithishkumarreddy/Documents/VeriCall`):**
   - Owns `shared/vericall_shared/**`, `service_a_orchestrator/orchestrator/**`, `service_b_verifier/math_verifier/**`, `frontend/src/**`, and `infra/**`.
2. **CLI Gatekeeper Worktree (`/Users/nithishkumarreddy/Projects/vericall-harness`):**
   - Owns `AGENTS.md`, `.github/`, `.githooks/`, `Makefile`, `ruff.toml`, `eval_config.json`, `datasets/**`, and `tests/**`.
3. **Branch Promotion (`feat/*` & `gatekeeper/*` -> `develop` -> `main`):**
   - Push feature and gatekeeper branches into `develop`.
   - **CLI vs IDE Push Provenance:** Gatekeeper worktree commits use worktree-scoped author `VeriCall CLI Gatekeeper (agy)`, `.githooks/commit-msg` prefixes `[CLI-GATEKEEPER] ` + trailer `Agent-Origin: CLI-Gatekeeper (antigravity-cli)`, and GitHub Actions renders `🛡️ [CLI-GATEKEEPER]` vs `🛠️ [IDE-BUILDER]` in `run-name` and `$GITHUB_STEP_SUMMARY`.
   - `main` is locked by GitHub Ruleset `main-branch-protection` + CI job `branch-and-boundary-policy`: **only Pull Requests from `develop` into `main` with all 7 required status checks green can merge**.
   - Verified milestones are tagged with immutable `ckpt-L0`..`ckpt-L6` tags (`checkpoint-tags-immutability` ruleset).

```bash
# Enable local pre-commit & pre-push guardrails
make install-hooks

# Sync GitHub Repository Rulesets (main, develop, ckpt-* tags)
make apply-rulesets
```

---

## Gatekeeper Verification & CI Commands (`Makefile`)

```bash
# Self-check all Gatekeeper tests, datasets, linters, DESIGN.json & hooks
make harness-self-check

# Verify & check deterministic golden statutory PDFs, WAV/PCM audio & SHA-256 ground truth
make verify-datasets
make check-fixtures

# Run Ruff lint, formatting, Mypy static typing, Decimal AST guard & Firestore rules audit
make lint
make format-check
make typecheck
make audit-rules

# Progressive L0 -> L6 Verification Suites
make test-l0   # Level 0: Schemas, [MM:SS] bounds, INR Lakhs/Crores, Decimal, SHA-256, fixtures
make test-l1   # Level 1: Service B Decimal bps/DIO math, Stage 3 sealer, raw A2A 1.x wire & trace
make test-l2   # Level 2: Golden PDF traps (Page 9 white-on-white), Model Armor, DLP, BigQuery 768d drift
make test-l3   # Level 3: ADK 2.x >=18-case conformance evals (Recall >= 0.90, Precision >= 0.95)
make test-l4   # Level 4: SSE stage telemetry, RFC 9110 Range (206/416) & Gemini 3.8 Live PCM WS
make test-l5   # Level 5: Playwright headless Chromium E2E on Editorial Sheet UI + Firestore rules
make test-l6   # Level 6: Zero-Trust Cloud Run perimeter (401/403) & Cloud Trace span correlation

# Enforce >=85% coverage across canonical shared contracts
make coverage
```
