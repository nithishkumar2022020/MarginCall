#!/usr/bin/env bash
# Turnkey Azure Deployment for MarginCall (VeriCall)
# Provisions ACR, Container Apps (Public Orchestrator + Internal Zero-Trust Verifier),
# Cosmos DB Serverless, Blob Vault (HTTP 206 Range CORS), App Insights, and Static Web App.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
BICEP_FILE="${SCRIPT_DIR}/main.bicep"

AZURE_SUBSCRIPTION_ID="${AZURE_SUBSCRIPTION_ID:-}"
AZURE_RESOURCE_GROUP="${AZURE_RESOURCE_GROUP:-}"
AZURE_LOCATION="${AZURE_LOCATION:-}"
AZURE_SWA_LOCATION="${AZURE_SWA_LOCATION:-}"
AZURE_ENVIRONMENT_NAME="${AZURE_ENVIRONMENT_NAME:-}"
AZURE_ACR_NAME="${AZURE_ACR_NAME:-}"
GEMINI_API_KEY="${GEMINI_API_KEY:-}"
INTERNAL_TASK_SECRET="${INTERNAL_TASK_SECRET:-}"
IMAGE_TAG="${IMAGE_TAG:-}"
ENV_FILE=""

DRY_RUN="false"
SKIP_FRONTEND="false"
SKIP_SEED="false"

usage() {
  cat <<'EOF'
Usage: ./infra/azure/deploy_azure.sh [OPTIONS]

Deploys MarginCall (VeriCall) to Microsoft Azure using Azure Container Apps,
Cosmos DB Serverless, Blob Storage, Application Insights, and Static Web Apps.

Options:
  --env-file <path> Load environment variables from <path> (defaults to .env.azure if present)
  --dry-run         Validate Bicep/Dockerfile paths and print execution plan without mutating Azure
  --skip-frontend   Deploy ACR images and Bicep backend infrastructure only
  --skip-seed       Skip seeding showcase AuditReports and media into Cosmos DB & Blob Storage
  -h, --help        Show this help message and exit

Environment Variables:
  GEMINI_API_KEY          Required for live deployment (Google AI Studio / Gemini API key)
  INTERNAL_TASK_SECRET    Optional shared secret (auto-generated via openssl rand -hex 24 if unset)
  AZURE_SUBSCRIPTION_ID   Optional Azure subscription ID (uses active 'az account show' if unset)
  AZURE_RESOURCE_GROUP    Target Resource Group (default: rg-margincall-prod)
  AZURE_LOCATION          Azure region for backend & data plane (default: centralus)
  AZURE_SWA_LOCATION      Static Web Apps region: centralus|eastus2|westus2|westeurope|eastasia (default: centralus)
  AZURE_ENVIRONMENT_NAME  Short environment suffix (default: prod)
  AZURE_ACR_NAME          Optional custom ACR name (5-50 lowercase alphanumeric)
  IMAGE_TAG               Container image tag (default: current git short SHA)
EOF
}

load_env_file() {
  local file_path="$1"
  local line key value
  while IFS= read -r line || [[ -n "${line}" ]]; do
    [[ -z "${line}" || "${line}" =~ ^[[:space:]]*# ]] && continue
    line="${line#export }"
    if [[ "${line}" =~ ^([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
      key="${BASH_REMATCH[1]}"
      value="${BASH_REMATCH[2]}"
      if [[ "${value}" =~ ^\"(.*)\"$ ]]; then
        value="${BASH_REMATCH[1]}"
      elif [[ "${value}" =~ ^\'(.*)\'$ ]]; then
        value="${BASH_REMATCH[1]}"
      fi
      if [[ -z "${!key:-}" ]]; then
        export "${key}=${value}"
      fi
    fi
  done < "${file_path}"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file)
      if [[ $# -lt 2 ]]; then
        echo "ERROR: --env-file requires a file path." >&2
        exit 1
      fi
      ENV_FILE="$2"
      shift 2
      ;;
    --dry-run)
      DRY_RUN="true"
      shift
      ;;
    --skip-frontend)
      SKIP_FRONTEND="true"
      shift
      ;;
    --skip-seed)
      SKIP_SEED="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: Unknown argument: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ -n "${ENV_FILE}" ]]; then
  if [[ ! -f "${ENV_FILE}" ]]; then
    echo "ERROR: Specified --env-file not found: ${ENV_FILE}" >&2
    exit 1
  fi
  echo "==> Loading environment variables from ${ENV_FILE}..."
  load_env_file "${ENV_FILE}"
elif [[ -f "${REPO_ROOT}/.env.azure" ]]; then
  echo "==> Loading environment variables from .env.azure..."
  load_env_file "${REPO_ROOT}/.env.azure"
fi

AZURE_RESOURCE_GROUP="${AZURE_RESOURCE_GROUP:-rg-margincall-prod}"
AZURE_LOCATION="${AZURE_LOCATION:-centralus}"
AZURE_SWA_LOCATION="${AZURE_SWA_LOCATION:-centralus}"
AZURE_ENVIRONMENT_NAME="${AZURE_ENVIRONMENT_NAME:-prod}"

SEED_SCRIPT="${REPO_ROOT}/scripts/seed_azure_cosmos_blob.py"
GIT_SHA="$(git -C "${REPO_ROOT}" rev-parse --short HEAD 2>/dev/null || echo "latest")"
IMAGE_TAG="${IMAGE_TAG:-${GIT_SHA}}"

derive_acr_name() {
  local seed="$1"
  local digest
  if command -v shasum >/dev/null 2>&1; then
    digest="$(printf '%s' "${seed}" | shasum -a 256 | cut -c1-10)"
  elif command -v sha256sum >/dev/null 2>&1; then
    digest="$(printf '%s' "${seed}" | sha256sum | cut -c1-10)"
  else
    digest="margincall"
  fi
  printf 'vericallacr%s' "${digest}"
}

for required_path in \
  "${BICEP_FILE}" \
  "${SEED_SCRIPT}" \
  "${REPO_ROOT}/service_b_verifier/Dockerfile" \
  "${REPO_ROOT}/service_a_orchestrator/Dockerfile" \
  "${REPO_ROOT}/frontend/package.json"; do
  if [[ ! -f "${required_path}" ]]; then
    echo "ERROR: Missing required file: ${required_path}" >&2
    exit 1
  fi
done

if [[ "${DRY_RUN}" == "true" ]]; then
  EFFECTIVE_ACR="${AZURE_ACR_NAME:-$(derive_acr_name "${AZURE_SUBSCRIPTION_ID:-dryrun}:${AZURE_RESOURCE_GROUP}:${AZURE_ENVIRONMENT_NAME}")}"
  echo "==> [DRY-RUN] MarginCall Azure Deployment Plan"
  echo "    Subscription ID : ${AZURE_SUBSCRIPTION_ID:-(active az CLI account)}"
  echo "    Resource Group  : ${AZURE_RESOURCE_GROUP} (${AZURE_LOCATION})"
  echo "    Static Web App  : ${AZURE_SWA_LOCATION} (Free tier)"
  echo "    ACR Registry    : ${EFFECTIVE_ACR}.azurecr.io"
  echo "    Build Extras    : [azure]"
  echo "    Verifier Image  : ${EFFECTIVE_ACR}.azurecr.io/vericall-math-verifier:${IMAGE_TAG}"
  echo "    Orchestrator Img: ${EFFECTIVE_ACR}.azurecr.io/vericall-orchestrator:${IMAGE_TAG}"
  echo "    Task Secret     : $([[ -n "${INTERNAL_TASK_SECRET}" ]] && echo "(provided via environment)" || echo "(auto-generated via openssl rand -hex 24)")"
  echo "    Showcase Seed   : $([[ "${SKIP_SEED}" == "true" ]] && echo "skipped (--skip-seed)" || echo "${SEED_SCRIPT}")"
  echo "    Bicep Template  : ${BICEP_FILE}"
  if command -v az >/dev/null 2>&1; then
    echo "==> [DRY-RUN] Compiling Bicep template via 'az bicep build'..."
    az bicep build --file "${BICEP_FILE}" --stdout >/dev/null
    echo "    Bicep compilation succeeded."
  else
    echo "    [INFO] 'az' CLI not installed locally; skipped 'az bicep build'."
  fi
  echo "==> [DRY-RUN] Validation complete. Zero Azure resources modified."
  exit 0
fi

for cmd in az npm npx openssl; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "ERROR: Required command '${cmd}' is not installed or not in PATH." >&2
    exit 1
  fi
done

if [[ -z "${GEMINI_API_KEY}" ]]; then
  echo "ERROR: GEMINI_API_KEY must be set in your environment (or .env.azure / --env-file) before live deployment." >&2
  exit 1
fi

if [[ -z "${INTERNAL_TASK_SECRET}" ]]; then
  INTERNAL_TASK_SECRET="$(openssl rand -hex 24)"
fi

if [[ -n "${AZURE_SUBSCRIPTION_ID}" ]]; then
  echo "==> Selecting Azure subscription ${AZURE_SUBSCRIPTION_ID}..."
  az account set --subscription "${AZURE_SUBSCRIPTION_ID}"
else
  AZURE_SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
fi

if [[ -z "${AZURE_ACR_NAME}" ]]; then
  AZURE_ACR_NAME="$(derive_acr_name "${AZURE_SUBSCRIPTION_ID}:${AZURE_RESOURCE_GROUP}:${AZURE_ENVIRONMENT_NAME}")"
fi

echo "==> [1/5] Ensuring Resource Group '${AZURE_RESOURCE_GROUP}' (${AZURE_LOCATION}) & ACR '${AZURE_ACR_NAME}'..."
az group create \
  --name "${AZURE_RESOURCE_GROUP}" \
  --location "${AZURE_LOCATION}" \
  --output none

if ! az acr show --name "${AZURE_ACR_NAME}" --resource-group "${AZURE_RESOURCE_GROUP}" >/dev/null 2>&1; then
  az acr create \
    --name "${AZURE_ACR_NAME}" \
    --resource-group "${AZURE_RESOURCE_GROUP}" \
    --location "${AZURE_LOCATION}" \
    --sku Basic \
    --admin-enabled false \
    --output none
fi

ACR_LOGIN_SERVER="$(az acr show --name "${AZURE_ACR_NAME}" --resource-group "${AZURE_RESOURCE_GROUP}" --query loginServer -o tsv)"
VERIFIER_IMAGE="${ACR_LOGIN_SERVER}/vericall-math-verifier:${IMAGE_TAG}"
ORCHESTRATOR_IMAGE="${ACR_LOGIN_SERVER}/vericall-orchestrator:${IMAGE_TAG}"

echo "==> [2/5] Building Service B & Service A container images remotely via 'az acr build' (INSTALL_EXTRAS=[azure])..."
az acr build \
  --registry "${AZURE_ACR_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --file "${REPO_ROOT}/service_b_verifier/Dockerfile" \
  --build-arg INSTALL_EXTRAS="[azure]" \
  --image "vericall-math-verifier:${IMAGE_TAG}" \
  --image "vericall-math-verifier:latest" \
  "${REPO_ROOT}"

az acr build \
  --registry "${AZURE_ACR_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --file "${REPO_ROOT}/service_a_orchestrator/Dockerfile" \
  --build-arg INSTALL_EXTRAS="[azure]" \
  --image "vericall-orchestrator:${IMAGE_TAG}" \
  --image "vericall-orchestrator:latest" \
  "${REPO_ROOT}"

DEPLOYMENT_NAME="vericall-${AZURE_ENVIRONMENT_NAME}-${IMAGE_TAG}"
echo "==> [3/5] Deploying Azure Bicep stack (${DEPLOYMENT_NAME})..."
az deployment group create \
  --name "${DEPLOYMENT_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --template-file "${BICEP_FILE}" \
  --parameters \
    location="${AZURE_LOCATION}" \
    staticWebAppLocation="${AZURE_SWA_LOCATION}" \
    environmentName="${AZURE_ENVIRONMENT_NAME}" \
    acrName="${AZURE_ACR_NAME}" \
    orchestratorImage="${ORCHESTRATOR_IMAGE}" \
    verifierImage="${VERIFIER_IMAGE}" \
    geminiApiKey="${GEMINI_API_KEY}" \
    internalTaskSecret="${INTERNAL_TASK_SECRET}" \
  --output none

ORCHESTRATOR_URL="$(az deployment group show \
  --name "${DEPLOYMENT_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --query "properties.outputs.orchestratorUrl.value" -o tsv)"
ORCHESTRATOR_HOST="$(az deployment group show \
  --name "${DEPLOYMENT_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --query "properties.outputs.orchestratorHost.value" -o tsv)"
VERIFIER_INTERNAL_URL="$(az deployment group show \
  --name "${DEPLOYMENT_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --query "properties.outputs.verifierInternalUrl.value" -o tsv)"
COSMOS_ENDPOINT="$(az deployment group show \
  --name "${DEPLOYMENT_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --query "properties.outputs.cosmosEndpoint.value" -o tsv)"
STORAGE_ACCOUNT_URL="$(az deployment group show \
  --name "${DEPLOYMENT_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --query "properties.outputs.storageAccountUrl.value" -o tsv)"
SWA_NAME="$(az deployment group show \
  --name "${DEPLOYMENT_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --query "properties.outputs.staticWebAppName.value" -o tsv)"
SWA_HOSTNAME="$(az deployment group show \
  --name "${DEPLOYMENT_NAME}" \
  --resource-group "${AZURE_RESOURCE_GROUP}" \
  --query "properties.outputs.staticWebAppHostname.value" -o tsv)"

if [[ "${SKIP_SEED}" != "true" ]]; then
  echo "==> [4/5] Seeding showcase AuditReports and media into Cosmos DB & Blob Storage..."
  SEED_CMD=()
  if command -v python3 >/dev/null 2>&1 && PYTHONPATH="${REPO_ROOT}/shared${PYTHONPATH:+:${PYTHONPATH}}" python3 -c "import azure.cosmos, azure.storage.blob, azure.identity, vericall_shared" >/dev/null 2>&1; then
    SEED_CMD=(python3)
  elif command -v uv >/dev/null 2>&1; then
    SEED_CMD=(uv run --project "${REPO_ROOT}/service_a_orchestrator" --with azure-cosmos --with azure-storage-blob --with azure-identity python3)
  elif command -v python3 >/dev/null 2>&1; then
    SEED_CMD=(python3)
  fi

  if [[ ${#SEED_CMD[@]} -eq 0 ]]; then
    echo "WARNING: Neither python3 nor uv is available; skipping showcase seeding." >&2
  elif ! "${SEED_CMD[@]}" "${SEED_SCRIPT}" \
      --cosmos-endpoint "${COSMOS_ENDPOINT}" \
      --storage-account-url "${STORAGE_ACCOUNT_URL}" \
      --orchestrator-url "${ORCHESTRATOR_URL}"; then
    echo "WARNING: Showcase seeding did not complete (caller may lack Cosmos/Blob data-plane RBAC)." >&2
    echo "         Grant your user 'Storage Blob Data Contributor' + Cosmos Built-in Data Contributor, then rerun:" >&2
    echo "         python3 scripts/seed_azure_cosmos_blob.py --cosmos-endpoint \"${COSMOS_ENDPOINT}\" --storage-account-url \"${STORAGE_ACCOUNT_URL}\" --orchestrator-url \"${ORCHESTRATOR_URL}\"" >&2
  fi
else
  echo "==> [4/5] Skipped showcase seeding (--skip-seed)."
fi

if [[ "${SKIP_FRONTEND}" != "true" ]]; then
  echo "==> [5/5] Building Editorial Sheet frontend (VITE_CLOUD_PROVIDER=azure) & publishing to Static Web Apps..."
  (
    cd "${REPO_ROOT}/frontend"
    if [[ -f "package-lock.json" ]]; then
      npm ci
    else
      npm install
    fi
    VITE_CLOUD_PROVIDER="azure" \
    VITE_API_BASE_URL="${ORCHESTRATOR_URL}" \
    VITE_API_WS_BASE_URL="wss://${ORCHESTRATOR_HOST}" \
    npm run build
  )

  SWA_DEPLOY_TOKEN="$(az staticwebapp secrets list \
    --name "${SWA_NAME}" \
    --resource-group "${AZURE_RESOURCE_GROUP}" \
    --query "properties.apiKey" -o tsv)"

  npx --yes @azure/static-web-apps-cli deploy "${REPO_ROOT}/frontend/dist" \
    --deployment-token "${SWA_DEPLOY_TOKEN}" \
    --env production
else
  echo "==> [5/5] Skipped frontend build/deploy (--skip-frontend)."
fi

echo ""
echo "==> Azure Deployment Complete!"
echo "    Static Web App UI      : https://${SWA_HOSTNAME}"
echo "    Orchestrator API (Pub) : ${ORCHESTRATOR_URL}"
echo "    Verifier A2A (Internal): ${VERIFIER_INTERNAL_URL}"
echo "    Health Check           : curl -fsS ${ORCHESTRATOR_URL}/api/healthz"
