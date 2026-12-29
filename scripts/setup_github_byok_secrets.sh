#!/usr/bin/env bash
# Populate GitHub Environment (`failover-byok`) Secrets & Variables from a local
# untracked `.env.byok` file for manual BYOK Cloud Run + Firebase failover deployment.

set -euo pipefail

ENV_FILE=".env.byok"
GITHUB_ENV_NAME="failover-byok"
REPO="${GITHUB_REPO:-nithishkumar2022020/MarginCall}"
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: scripts/setup_github_byok_secrets.sh [options]

Options:
  --env-file <path>      Path to local untracked BYOK env file (default: .env.byok)
  --github-env <name>    GitHub Environment name (default: failover-byok)
  --repo <owner/repo>    GitHub repository (default: nithishkumar2022020/MarginCall)
  --dry-run              Parse and validate keys without calling GitHub API
  -h, --help             Show this help message
EOF
}

while (( $# > 0 )); do
  case "$1" in
    --env-file)
      ENV_FILE="${2:?Missing argument for --env-file}"
      shift 2
      ;;
    --github-env)
      GITHUB_ENV_NAME="${2:?Missing argument for --github-env}"
      shift 2
      ;;
    --repo)
      REPO="${2:?Missing argument for --repo}"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "ERROR: Local BYOK file '${ENV_FILE}' not found. Create it locally (never commit it!)." >&2
  exit 1
fi

SECRET_KEYS=(
  "GCP_WIF_PROVIDER"
  "GCP_DEPLOYER_SA"
  "GCP_SA_KEY"
  "GEMINI_API_KEY"
  "INTERNAL_TASK_SECRET"
  "FIREBASE_TOKEN"
)

VARIABLE_KEYS=(
  "GCP_PROJECT_ID"
  "GCP_REGION"
  "GCS_VAULT_BUCKET"
  "FIREBASE_HOSTING_SITES"
  "GOOGLE_GENAI_USE_ENTERPRISE"
  "EXTRACTION_MODEL"
  "REASONING_MODEL"
  "EXPLICIT_CACHE_MODEL"
  "LIVE_MODEL"
  "MODEL_ARMOR_TEMPLATE"
  "ENABLE_CLOUD_DLP"
  "ENABLE_CLOUD_TRACE"
  "VITE_FIREBASE_API_KEY"
  "VITE_FIREBASE_PROJECT_ID"
  "VITE_FIREBASE_AUTH_DOMAIN"
  "VITE_FIREBASE_STORAGE_BUCKET"
  "VITE_FIREBASE_MESSAGING_SENDER_ID"
  "VITE_FIREBASE_APP_ID"
)

is_member() {
  local needle="$1"
  shift
  local item
  for item in "$@"; do
    if [[ "${item}" == "${needle}" ]]; then
      return 0
    fi
  done
  return 1
}

if (( DRY_RUN == 0 )); then
  echo "Ensuring GitHub Environment '${GITHUB_ENV_NAME}' exists on ${REPO}..."
  gh api --method PUT "repos/${REPO}/environments/${GITHUB_ENV_NAME}" > /dev/null
fi

SECRETS_SET=0
VARS_SET=0

while IFS= read -r raw_line || [[ -n "${raw_line}" ]]; do
  line="${raw_line#"${raw_line%%[![:space:]]*}"}"
  if [[ -z "${line}" || "${line}" == \#* ]]; then
    continue
  fi
  if [[ "${line}" == export[[:space:]]* ]]; then
    line="${line#export }"
    line="${line#"${line%%[![:space:]]*}"}"
  fi
  if [[ "${line}" != *=* ]]; then
    continue
  fi

  key="${line%%=*}"
  val="${line#*=}"
  key="${key%"${key##*[![:space:]]}"}"

  # Strip optional matching surrounding single or double quotes
  if [[ "${val}" =~ ^\"(.*)\"$ ]]; then
    val="${BASH_REMATCH[1]}"
  elif [[ "${val}" =~ ^\'(.*)\'$ ]]; then
    val="${BASH_REMATCH[1]}"
  fi

  if [[ -z "${val}" ]]; then
    continue
  fi

  if is_member "${key}" "${SECRET_KEYS[@]}"; then
    if (( DRY_RUN == 1 )); then
      echo "[dry-run] Would set SECRET   ${key} (len=${#val}) in env '${GITHUB_ENV_NAME}' on ${REPO}"
    else
      echo "Setting GitHub Secret '${key}' in env '${GITHUB_ENV_NAME}'..."
      printf '%s' "${val}" | gh secret set "${key}" --env "${GITHUB_ENV_NAME}" --repo "${REPO}"
    fi
    SECRETS_SET=$((SECRETS_SET + 1))
  elif is_member "${key}" "${VARIABLE_KEYS[@]}"; then
    if (( DRY_RUN == 1 )); then
      echo "[dry-run] Would set VARIABLE ${key}='${val}' in env '${GITHUB_ENV_NAME}' on ${REPO}"
    else
      echo "Setting GitHub Variable '${key}' in env '${GITHUB_ENV_NAME}'..."
      gh variable set "${key}" --env "${GITHUB_ENV_NAME}" --repo "${REPO}" --body "${val}"
    fi
    VARS_SET=$((VARS_SET + 1))
  else
    echo "[skip] Unrecognized key '${key}' in ${ENV_FILE} (ignored)"
  fi
done < "${ENV_FILE}"

MODE_LABEL="live"
if (( DRY_RUN == 1 )); then
  MODE_LABEL="dry-run"
fi
echo "Completed (mode=${MODE_LABEL}): ${SECRETS_SET} secret(s), ${VARS_SET} variable(s) processed for '${GITHUB_ENV_NAME}'."
