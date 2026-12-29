# BYOK (`GEMINI_API_KEY`) Standby & Failover Deployment Runbook

This runbook documents how to switch VeriCall (**MarginCall**) onto a fresh Google Cloud / Firebase project backed by a Bring-Your-Own **`GEMINI_API_KEY`** (Google AI Studio / Gemini Developer API) **only when existing Vertex Enterprise hackathon credits expire**.

---

## 1. Zero-Impact Guarantee on the Active `gemini-sprints26hyd-1328` Deployment (`https://gemini-sprints26hyd-1328.web.app`)

Nothing in this failover setup modifies or triggers against the live **`gemini-sprints26hyd-1328`** deployment (`https://gemini-sprints26hyd-1328.web.app`) during normal development:

1. **Manual `workflow_dispatch` Only:** `.github/workflows/deploy-failover-byok.yml` has **zero** `push`, `pull_request`, or `schedule` triggers. Normal commits and PRs run only `.github/workflows/ci.yml`.
2. **Dual Safety Interlock:** Even when triggered manually, `dry_run` defaults to `true`, and live GCP deployment is hard-blocked unless `dry_run` is explicitly unchecked (`false`) **and** `confirm_failover` equals the exact string `SWITCHOVER`.
3. **Tracked Config Files Untouched:** `frontend/firebase.json` and `frontend/.firebaserc` remain pointed at `gemini-sprints26hyd-1328`. During failover deployment, the workflow dynamically renders an untracked `/tmp/firebase.failover.json` inside `/tmp/vericall-firebase-deploy/`.
4. **Runtime Default Unchanged:** When `GEMINI_API_KEY` is unset, both `service_a_orchestrator` and `service_b_verifier` default to `GOOGLE_GENAI_USE_ENTERPRISE=true` on Vertex AI, preserving 100% parity with existing live behavior and test suites. In BYOK mode (`GOOGLE_GENAI_USE_ENTERPRISE=false`), `build_media_part` automatically switches from `gs://` URIs (which AI Studio rejects) to inline bytes / local media cache while keeping Zero-Trust Cloud Run OIDC (`--no-allow-unauthenticated`) between Service A and Service B.

---

## 2. GitHub Environment (`failover-byok`) Secrets & Variables

All failover configuration is isolated inside the **`failover-byok`** GitHub Environment on `nithishkumar2022020/MarginCall`:

### Environment Secrets (`gh secret set --env failover-byok`)

| Secret Name | Required | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | **Yes** | Google AI Studio / Gemini Developer API key mounted into Cloud Run via Secret Manager (`vericall-gemini-api-key`) |
| `GCP_WIF_PROVIDER` | **Recommended** | Workload Identity Federation provider resource (`projects/<num>/locations/global/workloadIdentityPools/.../providers/...`) for keyless OIDC auth |
| `GCP_DEPLOYER_SA` | **Recommended** | Deployer Service Account email paired with `GCP_WIF_PROVIDER` |
| `GCP_SA_KEY` | Fallback only | Service Account JSON key used **only** if `GCP_WIF_PROVIDER` + `GCP_DEPLOYER_SA` are not set |
| `INTERNAL_TASK_SECRET` | Optional | Shared secret for `/internal/tasks/run-audit` (auto-generated into Secret Manager if omitted) |
| `FIREBASE_TOKEN` | Optional | Optional `firebase login:ci` token fallback if the GCP deployer SA lacks Firebase Hosting admin IAM |

### Environment Variables (`gh variable set --env failover-byok`)

| Variable Name | Default if Unset | Purpose |
|---|---|---|
| `GCP_PROJECT_ID` | *(Required)* | Target failover Google Cloud & Firebase project ID |
| `GCP_REGION` | `us-central1` | Cloud Run, Artifact Registry, GCS & Firestore region |
| `GCS_VAULT_BUCKET` | *(Required)* | Target GCS bucket name (e.g. `<project-id>-vericall-vault`) |
| `FIREBASE_HOSTING_SITES` | `${GCP_PROJECT_ID}` | Single site ID (e.g. `<YOUR_HOSTING_SITE>`) or comma-separated Hosting site IDs |
| `GOOGLE_GENAI_USE_ENTERPRISE` | `false` | Switches ADK 2.x & `google-genai` from Vertex Enterprise IAM to `GEMINI_API_KEY` |
| `EXTRACTION_MODEL` | `gemini-4-neon` | Specialist audio/filing/drift extraction model |
| `REASONING_MODEL` | `gemini-4-carbon` | Synthesizer, Compliance Critic & Service B `BuiltInCodeExecutor` model |
| `EXPLICIT_CACHE_MODEL` | `gemini-3.8-flash` | Explicit context cache fallback model |
| `LIVE_MODEL` | `gemini-3.8-live` | Bidirectional 16kHz -> 24kHz PCM Live Voice Copilot model |
| `MODEL_ARMOR_TEMPLATE` | `""` | Leave empty on free-tier BYOK projects (uses deterministic regex/steganography shield) |
| `ENABLE_CLOUD_DLP` | `false` | Set `false` on free-tier projects without Cloud DLP API quota (uses built-in PAN/SSN/PII regex redactor) |
| `ENABLE_CLOUD_TRACE` | `true` | Enables W3C `traceparent` + Cloud Trace span export |
| `VITE_FIREBASE_API_KEY` | *(Recommended)* | Public Firebase Web App `apiKey` of the new Firebase project |
| `VITE_FIREBASE_PROJECT_ID` | `${GCP_PROJECT_ID}` | Firebase Web App `projectId` |
| `VITE_FIREBASE_AUTH_DOMAIN` | `<project>.firebaseapp.com` | Firebase Auth domain (enable Anonymous Sign-In in Firebase Console) |
| `VITE_FIREBASE_STORAGE_BUCKET` | `<project>.firebasestorage.app` | Firebase Web config storage bucket |
| `VITE_FIREBASE_MESSAGING_SENDER_ID` | `""` | Firebase Web App `messagingSenderId` |
| `VITE_FIREBASE_APP_ID` | `""` | Firebase Web App `appId` |

---

## 3. Populating Secrets & Variables Locally (`setup_github_byok_secrets.sh`)

1. Create a local, untracked `.env.byok` file (blocked from git commits by `.gitignore` and `.githooks/pre-commit`):

```dotenv
# Secrets
GEMINI_API_KEY=<YOUR_AI_STUDIO_GEMINI_API_KEY>
GCP_WIF_PROVIDER=projects/1234567890/locations/global/workloadIdentityPools/github-pool/providers/github-oidc
GCP_DEPLOYER_SA=github-deployer@your-failover-project.iam.gserviceaccount.com
INTERNAL_TASK_SECRET=<REPLACE_WITH_RANDOM_SECRET>

# Variables
GCP_PROJECT_ID=your-failover-project
GCP_REGION=us-central1
GCS_VAULT_BUCKET=your-failover-project-vericall-vault
FIREBASE_HOSTING_SITES=your-failover-project
GOOGLE_GENAI_USE_ENTERPRISE=false
ENABLE_CLOUD_DLP=false
ENABLE_CLOUD_TRACE=true
VITE_FIREBASE_API_KEY=<YOUR_NEW_FIREBASE_WEB_API_KEY>
VITE_FIREBASE_PROJECT_ID=your-failover-project
VITE_FIREBASE_APP_ID=1:1234567890:web:000000000000
```

2. Validate in `--dry-run` mode first, then push to the `failover-byok` GitHub Environment:

```bash
# 1. Dry-run check (zero network calls; secret values masked)
./scripts/setup_github_byok_secrets.sh --env-file .env.byok --dry-run

# 2. Upload Secrets & Variables to GitHub Environment 'failover-byok'
./scripts/setup_github_byok_secrets.sh --env-file .env.byok

# 3. Shred local plaintext file once stored in GitHub Secrets
rm -f .env.byok
```

---

## 4. Triggering Failover When Credits Expire

### Step A — Preflight Dry-Run (`dry_run=true`, Safe Anytime)
 Validates snapshot schemas & SHA-256 proofs (`scripts/bootstrap_byok_project.py --dry-run`), builds the Vite bundle, renders `/tmp/firebase.failover.json`, and builds both Service A & Service B Docker images without touching GCP:

```bash
gh workflow run deploy-failover-byok.yml \
  --repo nithishkumar2022020/MarginCall \
  -f dry_run=true \
  -f confirm_failover=DRY_RUN \
  -f environment_name=failover-byok
```

### Step B — Live Switchover (`dry_run=false` + `confirm_failover=SWITCHOVER`)
Provisions APIs, Artifact Registry, GCS Vault, Firestore Native, Secret Manager secrets, private Service B (`--no-allow-unauthenticated` + OIDC `roles/run.invoker` for Service A), public Service A, Firestore security rules, and Firebase Hosting rewrites, then runs `scripts/bootstrap_byok_project.py` to seed all 3 institutional statutory reports (`HP Inc.` 10-Q, `Infosys Limited` SEBI Reg 33, `Fractal Analytics Limited` SEBI DRHP) from `datasets/showcase_seed_snapshot.json` and upload the exact full-length filings and 2-minute executive call audio bundles from `datasets/showcase_media/{showcase_us_10q,showcase_sebi_lodr,showcase_ipo_drhp}/{filing.pdf,audio.mp3}` (`< 1 MB` per MP3) to `gs://<bucket>/audits/{audit_id}/...` so failover playback, `[MM:SS]` seeks, and `#page=N` citations match 1:1:

```bash
gh workflow run deploy-failover-byok.yml \
  --repo nithishkumar2022020/MarginCall \
  -f dry_run=false \
  -f confirm_failover=SWITCHOVER \
  -f seed_showcase_data=true \
  -f environment_name=failover-byok
```

### Step C — Post-Switchover Conformance Check
Once the workflow completes, run the 20-surface live audit against the new Hosting URL:

```bash
VERICALL_UI_URL="https://<your-failover-project>.web.app" \
  uv run --project service_a_orchestrator --python 3.12 --with playwright \
  python tests/level7_resilience/run_verification_round.py \
  --url "https://<your-failover-project>.web.app" \
  --round 1
```
