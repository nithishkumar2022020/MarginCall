# DECISIONS.md — VeriCall Architecture, Verification & CI/CD Trade-Offs

## ADR-001: Isolated Git Worktree for Adversarial Two-Agent Verification
- **Context:** When a single coding agent writes both product code and test assertions in the same working tree, it faces two failure modes: (1) accidental staging or overwriting of active uncommitted product work, and (2) subtle test-weakening ("grading its own homework") when an edge case fails.
- **Decision:** Provision `/Users/nithishkumarreddy/Projects/vericall-harness` on `gatekeeper/harness` via `git worktree add` while leaving `/Users/nithishkumarreddy/Documents/VeriCall` completely undisturbed. Wire `tests/conftest.py` to resolve `VERICALL_APP_ROOT` dynamically (pointing to the local IDE workspace during diagnostic runs and to the committed monorepo root in GitHub Actions) while enforcing role ownership in both `.githooks/pre-commit` and CI (`ast_precision_linter.py --check-gatekeeper-diff`).
- **Trade-Off:** Requires explicit `VERICALL_DATASETS_DIR` / `sys.path` wiring in `tests/conftest.py`, which we centralized once so individual test modules stay completely path-agnostic.

## ADR-002: `develop -> main` PR-Only Promotion Without Self-Approval Deadlock
- **Context:** In a single-maintainer repository (`nithishkumar2022020/MarginCall`), setting `required_approving_review_count >= 1` in GitHub branch rulesets deadlocks every Pull Request because GitHub forbids authors from approving their own PRs. Conversely, leaving `main` unprotected allows accidental direct pushes or untested merges from ad-hoc branches.
- **Decision:** Combine three layers:
  1. GitHub Ruleset `main-branch-protection`: enforces `pull_request` (`required_approving_review_count: 0`, `required_review_thread_resolution: true`), `required_linear_history`, `non_fast_forward`, `deletion`, and `strict_required_status_checks_policy: true` across all 7 CI jobs.
  2. CI Job `branch-and-boundary-policy`: hard-fails any PR targeting `main` unless `github.head_ref == 'develop'` and `github.event.pull_request.head.repo.full_name == github.repository`.
  3. CI Job `monorepo-completeness-gate`: hard-fails any PR targeting `main` unless all 8 monorepo pillars (`shared`, `service_a_orchestrator`, `service_b_verifier`, `frontend`, `infra`, `datasets`, `tests`, `AGENTS.md`) are committed in git.
- **Trade-Off:** Every production release requires two merges (`feat/*` or `gatekeeper/*` -> `develop`, then `develop` -> `main`), trading one extra PR step for deterministic release integrity and zero solo-maintainer lockouts.

## ADR-003: AST-Enforced `Decimal` Precision + Deterministic Stage-3 SHA-256 Sealing
- **Context:** IEEE-754 `float` arithmetic introduces representation drift (e.g., `0.1 + 0.2 != 0.3`, basis-point half-way rounding inconsistencies), and LLM structured-output sealers can hallucinate or copy stale verification hashes.
- **Decision:**
  1. Enforce `decimal.Decimal` (`ROUND_HALF_UP`) across `vericall_shared` and `service_b_verifier/math_verifier`, guarded statically in CI by `tests/tools/ast_precision_linter.py` (`VC-DEC-001`) and `VC-DET-002` (banning unguarded `uuid4()` outside `deterministic_id`).
  2. Verify in Level 1 that Service B's Stage 3 pure-Python function (`seal_cryptographic_hashes`) deterministically overwrites `sha256_proof_hash` using `compute_proof_hash(pair_id, python_code, stdout)` regardless of what Stage 2 LLM output contained.
  3. Serialize `Decimal` cleanly across JSON and Gemini `output_schema` via `CoercedDecimal` (`Annotated[Decimal, ...]`) custom validators/serializers, trading small schema boilerplate for bit-exact financial non-repudiation.

## ADR-004: Compact Deterministic Offline Fixtures + Opt-In Live `gemini-3.8-flash-tts` & GCP Conformance
- **Context:** Hard-blocking GitHub Actions runs on every push and PR must execute in under ~2 minutes without requiring external secrets on forks/PRs or bloating git history with `> 5 MB` binary media, yet institutional conformance still requires testing real multi-page PDF streams (including raw `1 1 1 rg` / `1 Tf` white-on-white prompt injection operators), valid RIFF WAV/16kHz PCM audio, and live Cloud Run Zero-Trust IAM (`401`/`403`).
- **Decision:** Keep deterministic `< 500 KB` statutory PDFs, RIFF WAVs, 16kHz PCM `.raw` analyst prompts, and `ground_truth.json` hashes verified offline on every CI push (`datasets/build_datasets.py --verify` & `datasets/generate_fixtures.py --check`), while gating live `gemini-3.8-flash-tts` synthesis (`--live-tts`) and live Cloud Run / Model Armor / BigQuery / `gemini-3.8-live` probes behind `@pytest.mark.live_gcp` (`workflow_dispatch` and local `RUN_LIVE_GCP_TESTS=1`).
