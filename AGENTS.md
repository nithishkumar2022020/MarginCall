# AGENTS.md — VeriCall Build, Governance & Verification Rules

This file governs how coding agents (**CLI Gatekeeper** and **IDE Builder**) collaborate on **VeriCall** (`nithishkumar2022020/MarginCall`, Google Cloud project `gemini-sprints26hyd-1328`) without stepping on each other's tests, contracts, or uncommitted workspaces.

---

## 1. Adversarial Two-Agent Role Boundaries

- **CLI Gatekeeper (`AGENTS.md`, `.github/`, `.githooks/`, `Makefile`, `ruff.toml`, `README.md`, `DECISIONS.md`, `eval_config.json`, `datasets/**`, `tests/**`):**
  - Operates in an isolated Git worktree (`/Users/nithishkumarreddy/Projects/vericall-harness` on `gatekeeper/*` branches).
  - Owns golden statutory/audio fixtures, adversarial contract suites (`L0`–`L6`), ADK conformance benchmarks, custom AST/Design/Firestore linters (`tests/tools/`), CI workflows, GitHub Repository Rulesets, and immutable checkpoint tags (`ckpt-L0`..`ckpt-L6`).
  - **Never** modifies `shared/vericall_shared/**`, `service_a_orchestrator/orchestrator/**`, `service_b_verifier/math_verifier/**`, or `frontend/src/**`.
  - **Never** touches `/Users/nithishkumarreddy/Documents/VeriCall`'s uncommitted working tree.

- **IDE Builder (`shared/vericall_shared/**`, `service_a_orchestrator/orchestrator/**`, `service_b_verifier/math_verifier/**`, `frontend/src/**`, `infra/**`):**
  - Operates in `/Users/nithishkumarreddy/Documents/VeriCall` on `feat/*` / `builder/*` branches targeting `develop`.
  - Implements backend agents, A2A services, GCP IaC, Firestore security rules, and Editorial Sheet UI components (using canonical tokens from `DESIGN.json`).
  - **Never** edits, skips (`@pytest.mark.skip`), or weakens Gatekeeper test assertions, coverage thresholds (`>= 85%`), or golden fixtures just to force a green run.

---

## 2. Branch Topology, Git Hooks & GitHub Rulesets

1. **`feat/*` & `gatekeeper/*` -> `develop` -> `main` Promotion Flow & Mandatory `@nithishkumar2022020` Review:**
   - **Always open Pull Requests (`feat/*` or `gatekeeper/*` -> `develop`, and `develop` -> `main`) and tag `@nithishkumar2022020` for review every time** (enforced via `.github/CODEOWNERS` and `.github/pull_request_template.md`).
   - All Gatekeeper (`gatekeeper/*`) and Builder (`feat/*`) changes land on `develop` first, where `.github/workflows/ci.yml` executes full lint, type, security, Decimal-precision, dataset, unit/contract, frontend, and completeness gates.
   - **`main` is strictly PR-only from `develop`:**
     - Local `.githooks/pre-push` blocks any direct `git push origin main`.
     - GitHub Ruleset `main-branch-protection` blocks direct pushes, force-pushes, and deletions, enforces linear history, resolves review threads (`required_approving_review_count: 0` to avoid solo-author deadlocks), and strictly requires all 7 core CI checks (`branch-and-boundary-policy`, `harness-self-check`, `python-quality-and-decimal-guard`, `unit-and-contract-coverage`, `frontend-and-rules-audit`, `infra-and-container-lint`, `monorepo-completeness-gate`).
     - Job `branch-and-boundary-policy` **hard-fails** any Pull Request targeting `main` unless `github.head_ref == 'develop'` from the same repository.
2. **Pre-Commit, Commit-Msg Provenance & Boundary Enforcement (`.githooks/`):**
   - Enable locally with `make install-hooks` (`git config core.hooksPath .githooks`).
   - **CLI vs IDE Push Provenance (`.githooks/commit-msg` + Worktree Author):**
     - The CLI Gatekeeper worktree sets `git config --worktree user.name "VeriCall CLI Gatekeeper (agy)"` (leaving the IDE Builder workspace git author untouched).
     - `.githooks/commit-msg` automatically prefixes Gatekeeper commit subjects with `[CLI-GATEKEEPER] ` and appends the `Agent-Origin: CLI-Gatekeeper (antigravity-cli)` git trailer.
     - `.github/workflows/ci.yml` dynamically titles runs `🛡️ [CLI-GATEKEEPER] ...` vs `🛠️ [IDE-BUILDER] ...` via `run-name` and writes a **Push Provenance** table to `$GITHUB_STEP_SUMMARY`.
   - **Secret, Size & Role Guard (`.githooks/pre-commit`):**
     - Rejects `.env`, `*credentials*.json`, `*service-account*.json`, `*.pem`, `*.key`, leaked GCP/GitHub/OAuth tokens, and staged blobs `> 5 MB`.
     - Rejects staged edits to IDE Builder paths whenever the current branch starts with `gatekeeper/`.
3. **Immutable Checkpoint Tags (`checkpoint-tags-immutability`):**
   - Tags matching `refs/tags/ckpt-*` cannot be deleted or force-moved once pushed.

---

## 3. Progressive Verification Ladder (`Red -> Green -> Tag`)

1. **Red:** CLI Gatekeeper authors or updates fixtures/assertions in `datasets/` and `tests/level{0..6}_*`; confirms any unimplemented contract fails for the exact expected reason without harness bugs.
2. **Green:** IDE Builder implements the minimum sound code in `shared/`, `service_b_verifier/`, `service_a_orchestrator/`, or `frontend/` until all deterministic suites, linters, and live conformance probes exit `0`.
3. **Tag:** Verify `git status --short` respects role boundaries, merge into `develop` (and `develop -> main` on milestone completion), and create an annotated checkpoint tag (`git tag -a ckpt-L0 -m "..."`).

| Checkpoint | Gatekeeper Suite | Core Contract Verified |
|---|---|---|
| **`ckpt-L0`** | `tests/level0_foundation/` | `[MM:SS]`/`[HH:MM:SS]` bounds (`<60` sec/min), INR `Lakhs`↔`Crores`, `CoercedDecimal` NaN/Inf/bool rejection, 64-hex `SHA-256` & `deterministic_id` |
| **`ckpt-L1`** | `tests/level1_verifier/` | Service B `Decimal` (`ROUND_HALF_UP`) bps/DIO/bridge math, Stage 3 `seal_cryptographic_hashes`, raw HTTP A2A 1.x protobuf `agent-card.json` & W3C `traceparent` |
| **`ckpt-L2`** | `tests/level2_datasets_and_security/` | Golden `US_10Q`, `SEBI_LODR`, `IPO_DRHP` PDF forensics (Page 9 white-on-white `Trap 5`), Model Armor `vericall-shield`, Cloud DLP PII redaction, BigQuery 768-dim `VECTOR_SEARCH` |
| **`ckpt-L3`** | `tests/level3_adk_evals/` | `>=18` forensic eval cases (`ADK_EVAL_MODE=true`), bounded compliance critic loop, session isolation, `Recall >= 0.90`, `Precision >= 0.95` (`<5 bps` false-positive suppression) |
| **`ckpt-L4`** | `tests/level4_streaming_and_live/` | SSE monotonic stage progression (`SECURITY_SCREEN -> SEALED`), RFC 9110 `Range` (`206`/`416`), `gemini-3.8-live` `16kHz -> 24kHz` PCM WebSocket copilot |
| **`ckpt-L5`** | `tests/e2e_ui/` | Headless Chromium Playwright E2E on Editorial Sheet (`#f6f4ef`, `#fffdf9`, `tabular-nums`), `±0.6s` waveform seek, `#page=N` PDF sync, SHA-256 drawer, `firestore.rules` audit |
| **`ckpt-L6`** | `tests/level6_gcp_perimeter/` | Live Cloud Run Zero-Trust (`401`/`403` on unauthenticated/unauthorized Service B calls) + distributed Cloud Trace spans across Service A and Service B |

---

## 4. Non-Negotiables

- Keep all financial arithmetic 100% deterministic via Python `decimal.Decimal` (`ROUND_HALF_UP`) + 64-hex `SHA-256` (`compute_proof_hash`) — zero `float()` math on monetary or basis-point quantities (enforced by `tests/tools/ast_precision_linter.py`).
- Preserve strict `[MM:SS]`-to-seconds bounds (`seconds < 60`, `minutes < 60` in `HH:MM:SS`) and INR `Lakhs`/`Crores` (`1 Crore = 100 Lakhs`) normalization contracts.
- Guard all identifier generation in `vericall_shared` through `deterministic_id` so `ADK_EVAL_MODE=true` runs are 100% reproducible.
- Never commit `.env`, service-account keys, OAuth tokens, or unverified scratch media `> 5 MB`.
