#!/usr/bin/env bash
# Idempotent GCP & Firebase Infrastructure Bootstrap for VeriCall
# Primary Project: gemini-sprints26hyd-1328 | Region: us-central1

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ID="${GCP_PROJECT_ID:-gemini-sprints26hyd-1328}"
REGION="${GCP_REGION:-us-central1}"
VAULT_BUCKET="gs://${PROJECT_ID}-vericall-vault"
AR_REPO="vericall-images"
TASKS_QUEUE="vericall-heavy-audits"
BQ_DATASET="vericall_warehouse"
BQ_TABLE="quarterly_corpus"
ORCHESTRATOR_SA_NAME="vericall-orchestrator-sa"
VERIFIER_SA_NAME="vericall-verifier-sa"
ORCHESTRATOR_SA="${ORCHESTRATOR_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
VERIFIER_SA="${VERIFIER_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "==> [1/9] Enabling required Google Cloud & Firebase APIs on ${PROJECT_ID}..."
gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  firestore.googleapis.com \
  cloudtasks.googleapis.com \
  secretmanager.googleapis.com \
  modelarmor.googleapis.com \
  dlp.googleapis.com \
  iam.googleapis.com \
  iamcredentials.googleapis.com \
  firebase.googleapis.com \
  firebasehosting.googleapis.com \
  identitytoolkit.googleapis.com \
  aiplatform.googleapis.com \
  bigquery.googleapis.com \
  storage.googleapis.com \
  cloudtrace.googleapis.com \
  logging.googleapis.com \
  --project="${PROJECT_ID}" \
  --quiet

echo "==> [2/9] Ensuring Zero-Trust Service Accounts..."
if ! gcloud iam service-accounts describe "${ORCHESTRATOR_SA}" --project="${PROJECT_ID}" --quiet >/dev/null 2>&1; then
  gcloud iam service-accounts create "${ORCHESTRATOR_SA_NAME}" \
    --display-name="VeriCall Orchestrator Service Account" \
    --description="Zero-Trust Service A Orchestrator SA" \
    --project="${PROJECT_ID}" \
    --quiet
fi

if ! gcloud iam service-accounts describe "${VERIFIER_SA}" --project="${PROJECT_ID}" --quiet >/dev/null 2>&1; then
  gcloud iam service-accounts create "${VERIFIER_SA_NAME}" \
    --display-name="VeriCall Math Verifier Service Account" \
    --description="Zero-Trust Service B Isolated Math Verifier SA" \
    --project="${PROJECT_ID}" \
    --quiet
fi

echo "==> Applying least-privilege IAM bindings (Service A: Orchestrator)..."
ORCHESTRATOR_ROLES=(
  "roles/aiplatform.user"
  "roles/datastore.user"
  "roles/bigquery.dataEditor"
  "roles/bigquery.jobUser"
  "roles/storage.objectAdmin"
  "roles/cloudtasks.enqueuer"
  "roles/dlp.user"
  "roles/cloudtrace.agent"
  "roles/logging.logWriter"
  "roles/modelarmor.user"
)
for role in "${ORCHESTRATOR_ROLES[@]}"; do
  if ! gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${ORCHESTRATOR_SA}" \
    --role="${role}" \
    --condition=None \
    --project="${PROJECT_ID}" \
    --quiet >/dev/null 2>&1; then
    echo "    [WARN] Project-level binding ${role} skipped (caller lacks resourcemanager.projects.setIamPolicy)."
  fi
done

if ! gcloud iam service-accounts add-iam-policy-binding "${ORCHESTRATOR_SA}" \
  --member="serviceAccount:${ORCHESTRATOR_SA}" \
  --role="roles/iam.serviceAccountTokenCreator" \
  --condition=None \
  --project="${PROJECT_ID}" \
  --quiet >/dev/null 2>&1; then
  echo "    [WARN] Self TokenCreator binding skipped (caller lacks iam.serviceAccounts.setIamPolicy)."
fi

echo "==> Applying least-privilege IAM bindings (Service B: Math Verifier — ZERO data-plane roles)..."
VERIFIER_ROLES=(
  "roles/aiplatform.user"
  "roles/cloudtrace.agent"
  "roles/logging.logWriter"
)
for role in "${VERIFIER_ROLES[@]}"; do
  if ! gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${VERIFIER_SA}" \
    --role="${role}" \
    --condition=None \
    --project="${PROJECT_ID}" \
    --quiet >/dev/null 2>&1; then
    echo "    [WARN] Project-level binding ${role} skipped (caller lacks resourcemanager.projects.setIamPolicy)."
  fi
done

echo "==> [3/9] Ensuring GCS Vault Bucket ${VAULT_BUCKET} (${REGION}) + Range CORS..."
if ! gcloud storage buckets describe "${VAULT_BUCKET}" --project="${PROJECT_ID}" --quiet >/dev/null 2>&1; then
  gcloud storage buckets create "${VAULT_BUCKET}" \
    --location="${REGION}" \
    --uniform-bucket-level-access \
    --project="${PROJECT_ID}" \
    --quiet
fi

CORS_TMP="$(mktemp)"
trap 'rm -f "${CORS_TMP}"' EXIT
cat >"${CORS_TMP}" <<'EOF'
[
  {
    "origin": ["*"],
    "method": ["GET", "HEAD", "OPTIONS"],
    "responseHeader": [
      "Range",
      "Content-Range",
      "Content-Type",
      "Authorization",
      "Accept-Ranges",
      "Content-Length"
    ],
    "maxAgeSeconds": 3600
  }
]
EOF

gcloud storage buckets update "${VAULT_BUCKET}" \
  --cors-file="${CORS_TMP}" \
  --project="${PROJECT_ID}" \
  --quiet

gcloud storage buckets add-iam-policy-binding "${VAULT_BUCKET}" \
  --member="serviceAccount:${ORCHESTRATOR_SA}" \
  --role="roles/storage.objectAdmin" \
  --project="${PROJECT_ID}" \
  --quiet >/dev/null

echo "==> [4/9] Ensuring Firestore (default) Native database (${REGION})..."
EXISTING_DB="$(gcloud firestore databases list --project="${PROJECT_ID}" --limit=5 --format="value(name)" --quiet)"
if [[ -z "${EXISTING_DB}" ]]; then
  gcloud firestore databases create \
    --location="${REGION}" \
    --type=firestore-native \
    --project="${PROJECT_ID}" \
    --quiet
else
  echo "    Firestore database already exists: ${EXISTING_DB}"
fi

echo "==> [5/9] Ensuring Artifact Registry Docker repository ${AR_REPO} (${REGION})..."
if ! gcloud artifacts repositories describe "${AR_REPO}" \
  --location="${REGION}" \
  --project="${PROJECT_ID}" \
  --quiet >/dev/null 2>&1; then
  gcloud artifacts repositories create "${AR_REPO}" \
    --location="${REGION}" \
    --repository-format=docker \
    --description="VeriCall Zero-Trust Container Images" \
    --project="${PROJECT_ID}" \
    --quiet
fi

echo "==> [6/9] Ensuring Cloud Tasks queue ${TASKS_QUEUE} (${REGION})..."
if ! gcloud tasks queues describe "${TASKS_QUEUE}" \
  --location="${REGION}" \
  --project="${PROJECT_ID}" \
  --quiet >/dev/null 2>&1; then
  gcloud tasks queues create "${TASKS_QUEUE}" \
    --location="${REGION}" \
    --max-attempts=3 \
    --min-backoff=10s \
    --max-backoff=120s \
    --max-concurrent-dispatches=10 \
    --max-dispatches-per-second=5 \
    --project="${PROJECT_ID}" \
    --quiet
fi

echo "==> [7/9] Ensuring BigQuery dataset ${BQ_DATASET} & table ${BQ_TABLE} (${REGION})..."
if ! bq --project_id="${PROJECT_ID}" show --dataset "${PROJECT_ID}:${BQ_DATASET}" >/dev/null 2>&1; then
  bq --project_id="${PROJECT_ID}" --location="${REGION}" mk --dataset "${PROJECT_ID}:${BQ_DATASET}"
fi
bq --project_id="${PROJECT_ID}" --location="${REGION}" query --use_legacy_sql=false <"${SCRIPT_DIR}/bigquery_schema.sql"
bq --project_id="${PROJECT_ID}" --location="${REGION}" query --use_legacy_sql=false \
  "GRANT \`roles/bigquery.dataEditor\` ON SCHEMA \`${PROJECT_ID}.${BQ_DATASET}\` TO \"serviceAccount:${ORCHESTRATOR_SA}\""

echo "==> [8/9] Ensuring Model Armor template vericall-shield (${REGION})..."
"${SCRIPT_DIR}/model_armor_setup.sh"

echo "==> [9/9] Ensuring Identity Platform Auth & Firebase Web App ('VeriCall Terminal')..."
ACCESS_TOKEN="$(gcloud auth print-access-token --quiet)"
curl -fsS -X POST \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" \
  -H "X-Goog-User-Project: ${PROJECT_ID}" \
  -H "Content-Type: application/json" \
  "https://identitytoolkit.googleapis.com/v2/projects/${PROJECT_ID}/identityPlatform:initializeAuth" \
  -d '{}' >/dev/null 2>&1 || true

curl -fsS -X PATCH \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" \
  -H "X-Goog-User-Project: ${PROJECT_ID}" \
  -H "Content-Type: application/json" \
  "https://identitytoolkit.googleapis.com/admin/v2/projects/${PROJECT_ID}/config?updateMask=signIn.anonymous,signIn.email,authorizedDomains" \
  -d "{
    \"signIn\": {
      \"anonymous\": {\"enabled\": true},
      \"email\": {\"enabled\": true, \"passwordRequired\": true}
    },
    \"authorizedDomains\": [
      \"${PROJECT_ID}.firebaseapp.com\",
      \"${PROJECT_ID}.web.app\",
      \"localhost\",
      \"127.0.0.1\"
    ]
  }" >/dev/null

echo "==> Bootstrap complete for ${PROJECT_ID} (${REGION})."
