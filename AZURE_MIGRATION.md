# MarginCall (VeriCall) — Google Cloud to Microsoft Azure Migration Guide

This guide deploys MarginCall on Microsoft Azure while preserving 100% deterministic Python `Decimal` (`ROUND_HALF_UP`) math, `SHA-256` cryptographic proof sealing, and Zero-Trust microservice isolation. Setting `CLOUD_PROVIDER=azure` activates the Azure adapters; leaving it unset keeps Google Cloud (`gcp`) as the default.

---

## 1. GCP → Azure Architecture Mapping

| Capability | Google Cloud (`CLOUD_PROVIDER=gcp`) | Microsoft Azure (`CLOUD_PROVIDER=azure`) |
|---|---|---|
| **Service A (`vericall-orchestrator`)** | Cloud Run (Public HTTPS + SSE + WebSocket) | **Azure Container Apps** (`ingress.external: true`, port `8080`, CORS enabled) |
| **Service B (`vericall-math-verifier`)** | Cloud Run (`--no-allow-unauthenticated`, OIDC) | **Azure Container Apps** (`ingress.external: false` — internal VNet ingress only) |
| **Zero-Trust Identity & RBAC** | Dedicated IAM SAs (`verifier-sa` has 0 data roles) | **User-Assigned Managed Identities** (`vericall-orchestrator-mi` has Blob + Cosmos RBAC; `vericall-verifier-mi` has **zero** data-plane roles) |
| **Frontend Hosting & Auth** | Firebase Hosting + Identity Platform | **Azure Static Web Apps** (Free tier SPA) + `azguest:<uid>` or Microsoft Entra ID (`EasyAuth` / OIDC) |
| **Audit Ledger Store** | Cloud Firestore (Native) | **Azure Cosmos DB for NoSQL** (Serverless, DB `vericall`, container `audits`, partition `/audit_id`) |
| **Statutory Media Vault** | Cloud Storage (`gs://...-vericall-vault`, `206` CORS) | **Azure Blob Storage** (`vericall-vault` container with RFC 9110 `Range` / `Content-Range` CORS) |
| **Historical Drift Vector Search** | BigQuery `VECTOR_SEARCH` (`quarterly_corpus`) | **Azure AI Search** (`2024-07-01` vector query + offline JSONL cosine fallback) |
| **Prompt Injection & PII Shield** | Model Armor (`vericall-shield`) + Cloud DLP | **Azure AI Content Safety Prompt Shields** + built-in deterministic PII & PDF steganography guard |
| **Async Heavy-Audit Queue** | Cloud Tasks (`vericall-heavy-audits`) | **Azure Service Bus Queue** (`vericall-heavy-audits` + in-process async task fallback) |
| **Distributed Telemetry** | Cloud Trace + Cloud Logging | **Azure Application Insights** + Log Analytics (`APPLICATIONINSIGHTS_CONNECTION_STRING`) |
| **GenAI Model Endpoint** | Vertex AI / Gemini Enterprise | **Google AI Studio (`GEMINI_API_KEY`)** (`GOOGLE_GENAI_USE_ENTERPRISE=false`) or **Azure AI Foundry** |

---

## 2. Prerequisites & `az login` Setup

1. Install **Azure CLI** (`az >= 2.60`) with Bicep (`az bicep install`) and **Node.js `>= 22`**.
2. Authenticate to Azure and export your Gemini key:

```bash
az login
az account set --subscription "<YOUR_AZURE_SUBSCRIPTION_ID>"
export AZURE_SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
export GEMINI_API_KEY="<YOUR_GEMINI_API_KEY>"
```

*(Optional)* Install Python Azure SDK extras when running Service A locally against live Azure resources:

```bash
uv pip install --project service_a_orchestrator -e "./service_a_orchestrator[azure]"
```

---

## 3. Deployment (One-Command CLI or Step-by-Step)

### Option A: Turnkey One-Command Script (No Local Docker Required)

```bash
# Preview compiled Bicep & image plan without mutating Azure:
./infra/azure/deploy_azure.sh --dry-run

# Provision ACR, remote-build images, deploy Bicep IaC, and publish Static Web App:
AZURE_RESOURCE_GROUP="rg-margincall-prod" \
AZURE_LOCATION="centralus" \
./infra/azure/deploy_azure.sh
```

### Option B: Manual Step-by-Step Commands

```bash
RG="rg-margincall-prod" && LOC="centralus" && ACR="vericallacr$(openssl rand -hex 4)"
az group create -n "${RG}" -l "${LOC}"
az acr create -n "${ACR}" -g "${RG}" -l "${LOC}" --sku Basic --admin-enabled false

# 1. Build Service B & Service A images remotely in Azure Container Registry
az acr build -r "${ACR}" -g "${RG}" -f service_b_verifier/Dockerfile -t vericall-math-verifier:v1 .
az acr build -r "${ACR}" -g "${RG}" -f service_a_orchestrator/Dockerfile -t vericall-orchestrator:v1 .

# 2. Deploy Container Apps, Cosmos DB Serverless, Blob Vault, Managed Identities & Static Web App
az deployment group create -n vericall-prod -g "${RG}" -f infra/azure/main.bicep \
  -p location="${LOC}" acrName="${ACR}" \
     orchestratorImage="${ACR}.azurecr.io/vericall-orchestrator:v1" \
     verifierImage="${ACR}.azurecr.io/vericall-math-verifier:v1" \
     geminiApiKey="${GEMINI_API_KEY}"

# 3. Build frontend in Azure mode & publish to Azure Static Web Apps
ORCH_URL="$(az deployment group show -n vericall-prod -g "${RG}" --query 'properties.outputs.orchestratorUrl.value' -o tsv)"
SWA_NAME="$(az deployment group show -n vericall-prod -g "${RG}" --query 'properties.outputs.staticWebAppName.value' -o tsv)"
(cd frontend && npm ci && VITE_CLOUD_PROVIDER=azure VITE_API_BASE_URL="${ORCH_URL}" VITE_API_WS_BASE_URL="${ORCH_URL/https:/wss:}" npm run build)
SWA_TOKEN="$(az staticwebapp secrets list -n "${SWA_NAME}" -g "${RG}" --query 'properties.apiKey' -o tsv)"
npx --yes @azure/static-web-apps-cli deploy ./frontend/dist --deployment-token "${SWA_TOKEN}" --env production
```

> **CI/CD Option:** Trigger [deploy-azure.yml](.github/workflows/deploy-azure.yml) manually via **Actions → Deploy MarginCall to Microsoft Azure (`workflow_dispatch`)** after configuring GitHub Environment secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` (Federated OIDC), and `GEMINI_API_KEY`.

---

## 4. Environment Variables Reference

| Variable | Target | Purpose |
|---|---|---|
| `CLOUD_PROVIDER=azure` | Service A & B | Activates Cosmos DB, Blob Storage, Entra/`azguest`, AI Search, Content Safety & App Insights adapters |
| `GEMINI_API_KEY` | Service A & B | Authenticates Gemini 4 / 3.8 Live calls (`GOOGLE_GENAI_USE_ENTERPRISE` defaults to `false` on Azure) |
| `SERVICE_B_URL` | Service A | Internal Container Apps FQDN (`https://vericall-math-verifier.internal.<env>.<region>.azurecontainerapps.io`) |
| `AZURE_COSMOS_ENDPOINT` | Service A | Cosmos DB NoSQL account URI (`vericall` DB / `audits` container via Managed Identity or `AZURE_COSMOS_KEY`) |
| `AZURE_STORAGE_ACCOUNT_URL` | Service A | Blob endpoint `https://<account>.blob.core.windows.net` (`AZURE_STORAGE_CONTAINER=vericall-vault`) |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Service A & B | Exports OpenTelemetry spans and structured trace links to Azure Application Insights |
| `AZURE_SEARCH_ENDPOINT` / `AZURE_CONTENT_SAFETY_ENDPOINT` | Service A | Optional Azure AI Search vector drift index & Prompt Shields endpoints (with deterministic local fallbacks) |
| `VITE_CLOUD_PROVIDER=azure` | Frontend | Enables zero-Firebase Azure institutional session (`azguest:<uid>`) + `VITE_API_BASE_URL` / `VITE_API_WS_BASE_URL` |

---

## 5. Post-Deploy Smoke Verification

```bash
# 1. Public Orchestrator health probe (expect HTTP 200)
curl -fsS "${ORCH_URL}/api/healthz"

# 2. Zero-Trust Perimeter check: Service B has '.internal.' FQDN and is unreachable from public internet
VERIFIER_URL="$(az deployment group show -n vericall-prod -g "${RG}" --query 'properties.outputs.verifierInternalUrl.value' -o tsv)"
echo "${VERIFIER_URL}" # -> https://vericall-math-verifier.internal.<env>.centralus.azurecontainerapps.io

# 3. Authenticated live forensic audit with deterministic SHA-256 proof sealing
curl -fsS -X POST "${ORCH_URL}/api/audits/run" \
  -H "Authorization: Bearer azguest:analyst-001" \
  -H "Content-Type: application/json" \
  -d '{"case_id":"US_10Q"}' | python3 -m json.tool | head -n 25
```
