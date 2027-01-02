@description('Primary Azure region for Container Apps, Cosmos DB, Storage, and ACR.')
param location string = resourceGroup().location

@allowed([
  'centralus'
  'eastus2'
  'westus2'
  'westeurope'
  'eastasia'
])
@description('Azure Static Web Apps region (Free tier supported regions).')
param staticWebAppLocation string = 'centralus'

@minLength(2)
@maxLength(12)
@description('Short environment identifier (e.g., prod, staging).')
param environmentName string = 'prod'

@minLength(5)
@maxLength(50)
@description('Globally unique Azure Container Registry name (lowercase alphanumeric).')
param acrName string = take('vericallacr${uniqueString(resourceGroup().id, environmentName)}', 32)

@description('Container image reference for Service A (vericall-orchestrator).')
param orchestratorImage string

@description('Container image reference for Service B (vericall-math-verifier).')
param verifierImage string

@secure()
@description('Gemini API key injected into Container Apps via secretRef.')
param geminiApiKey string

@secure()
@description('Internal HMAC/shared secret between Service A and background workers.')
param internalTaskSecret string = ''

var suffix = toLower(substring(uniqueString(resourceGroup().id, environmentName), 0, 8))
var storageAccountName = take('vericallst${uniqueString(resourceGroup().id, environmentName)}', 24)
var cosmosAccountName = 'vericall-cosmos-${suffix}'
var logAnalyticsName = 'vericall-logs-${environmentName}-${suffix}'
var appInsightsName = 'vericall-insights-${environmentName}-${suffix}'
var containerEnvName = 'vericall-cae-${environmentName}-${suffix}'
var staticWebAppName = 'vericall-swa-${environmentName}-${suffix}'

// Built-in Azure RBAC Role Definition GUIDs
var acrPullRoleDefinitionId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
var storageBlobDataContributorRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe')

// ---------------------------------------------------------------------------
// 1. Observability: Log Analytics Workspace + Application Insights
// ---------------------------------------------------------------------------
resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: logAnalyticsName
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: appInsightsName
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalytics.id
  }
}

// ---------------------------------------------------------------------------
// 2. Azure Container Registry (Zero-Trust Managed Identity pull, admin off)
// ---------------------------------------------------------------------------
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: acrName
  location: location
  sku: {
    name: 'Basic'
  }
  properties: {
    adminUserEnabled: false
    publicNetworkAccess: 'Enabled'
  }
}

// ---------------------------------------------------------------------------
// 3. Zero-Trust User-Assigned Managed Identities
//    - vericall-orchestrator-mi: Blob Data Contributor + Cosmos Data Contributor
//    - vericall-verifier-mi:     ZERO data-plane roles (isolated math verifier)
// ---------------------------------------------------------------------------
resource orchestratorIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'vericall-orchestrator-mi'
  location: location
}

resource verifierIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'vericall-verifier-mi'
  location: location
}

resource orchestratorAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, orchestratorIdentity.id, acrPullRoleDefinitionId)
  scope: acr
  properties: {
    principalId: orchestratorIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: acrPullRoleDefinitionId
  }
}

resource verifierAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, verifierIdentity.id, acrPullRoleDefinitionId)
  scope: acr
  properties: {
    principalId: verifierIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: acrPullRoleDefinitionId
  }
}

// ---------------------------------------------------------------------------
// 4. Azure Storage Account + vericall-vault Container (HTTP 206 Range CORS)
// ---------------------------------------------------------------------------
resource storageAccount 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageAccountName
  location: location
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storageAccount
  name: 'default'
  properties: {
    cors: {
      corsRules: [
        {
          allowedOrigins: [
            '*'
          ]
          allowedMethods: [
            'GET'
            'HEAD'
            'OPTIONS'
          ]
          allowedHeaders: [
            'Range'
            'Authorization'
            'Content-Type'
            'Accept'
            'If-None-Match'
            'If-Modified-Since'
          ]
          exposedHeaders: [
            'Range'
            'Content-Range'
            'Content-Type'
            'Accept-Ranges'
            'Content-Length'
            'ETag'
          ]
          maxAgeInSeconds: 3600
        }
      ]
    }
  }
}

resource vaultContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'vericall-vault'
  properties: {
    publicAccess: 'None'
  }
}

resource orchestratorBlobRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storageAccount.id, orchestratorIdentity.id, storageBlobDataContributorRoleId)
  scope: storageAccount
  properties: {
    principalId: orchestratorIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: storageBlobDataContributorRoleId
  }
}

// ---------------------------------------------------------------------------
// 5. Azure Cosmos DB for NoSQL (Serverless, DB: vericall, Container: audits)
// ---------------------------------------------------------------------------
resource cosmosAccount 'Microsoft.DocumentDB/databaseAccounts@2024-05-15' = {
  name: cosmosAccountName
  location: location
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    consistencyPolicy: {
      defaultConsistencyLevel: 'Session'
    }
    capabilities: [
      {
        name: 'EnableServerless'
      }
    ]
    locations: [
      {
        locationName: location
        failoverPriority: 0
        isZoneRedundant: false
      }
    ]
  }
}

resource cosmosDatabase 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2024-05-15' = {
  parent: cosmosAccount
  name: 'vericall'
  properties: {
    resource: {
      id: 'vericall'
    }
  }
}

resource cosmosContainer 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = {
  parent: cosmosDatabase
  name: 'audits'
  properties: {
    resource: {
      id: 'audits'
      partitionKey: {
        paths: [
          '/audit_id'
        ]
        kind: 'Hash'
        version: 2
      }
    }
  }
}

// Cosmos DB Built-in Data Contributor (00000000-0000-0000-0000-000000000002) for Orchestrator ONLY
resource orchestratorCosmosDataContributor 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2024-05-15' = {
  parent: cosmosAccount
  name: guid(cosmosAccount.id, orchestratorIdentity.id, '00000000-0000-0000-0000-000000000002')
  properties: {
    roleDefinitionId: '${cosmosAccount.id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002'
    principalId: orchestratorIdentity.properties.principalId
    scope: cosmosAccount.id
  }
}

// ---------------------------------------------------------------------------
// 6. Azure Container Apps Environment + Service B (Internal) + Service A (Public)
// ---------------------------------------------------------------------------
resource containerEnv 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: containerEnvName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logAnalytics.properties.customerId
        sharedKey: logAnalytics.listKeys().primarySharedKey
      }
    }
  }
}

resource verifierApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'vericall-math-verifier'
  location: location
  dependsOn: [
    verifierAcrPull
  ]
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${verifierIdentity.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: false
        targetPort: 8080
        transport: 'auto'
        allowInsecure: false
      }
      registries: [
        {
          server: acr.properties.loginServer
          identity: verifierIdentity.id
        }
      ]
      secrets: [
        {
          name: 'gemini-api-key'
          value: geminiApiKey
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'vericall-math-verifier'
          image: verifierImage
          resources: {
            cpu: json('1.0')
            memory: '2Gi'
          }
          env: [
            {
              name: 'PORT'
              value: '8080'
            }
            {
              name: 'CLOUD_PROVIDER'
              value: 'azure'
            }
            {
              name: 'GOOGLE_GENAI_USE_ENTERPRISE'
              value: 'false'
            }
            {
              name: 'GOOGLE_GENAI_USE_VERTEXAI'
              value: 'false'
            }
            {
              name: 'AZURE_CLIENT_ID'
              value: verifierIdentity.properties.clientId
            }
            {
              name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
              value: appInsights.properties.ConnectionString
            }
            {
              name: 'GEMINI_API_KEY'
              secretRef: 'gemini-api-key'
            }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 4
      }
    }
  }
}

resource orchestratorApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'vericall-orchestrator'
  location: location
  dependsOn: [
    orchestratorAcrPull
    orchestratorBlobRole
    orchestratorCosmosDataContributor
  ]
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${orchestratorIdentity.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8080
        transport: 'auto'
        allowInsecure: false
        corsPolicy: {
          allowedOrigins: [
            '*'
          ]
          allowedMethods: [
            'GET'
            'POST'
            'HEAD'
            'OPTIONS'
          ]
          allowedHeaders: [
            'Authorization'
            'Content-Type'
            'Range'
            'Accept'
            'X-VeriCall-Internal-Secret'
            'traceparent'
          ]
          exposeHeaders: [
            'Range'
            'Content-Range'
            'Accept-Ranges'
            'Content-Length'
            'Content-Type'
          ]
          maxAge: 3600
        }
      }
      registries: [
        {
          server: acr.properties.loginServer
          identity: orchestratorIdentity.id
        }
      ]
      secrets: [
        {
          name: 'gemini-api-key'
          value: geminiApiKey
        }
        {
          name: 'internal-task-secret'
          value: internalTaskSecret
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'vericall-orchestrator'
          image: orchestratorImage
          resources: {
            cpu: json('1.0')
            memory: '2Gi'
          }
          env: [
            {
              name: 'PORT'
              value: '8080'
            }
            {
              name: 'CLOUD_PROVIDER'
              value: 'azure'
            }
            {
              name: 'GOOGLE_GENAI_USE_ENTERPRISE'
              value: 'false'
            }
            {
              name: 'GOOGLE_GENAI_USE_VERTEXAI'
              value: 'false'
            }
            {
              name: 'ENABLE_CLOUD_DLP'
              value: 'false'
            }
            {
              name: 'AZURE_CLIENT_ID'
              value: orchestratorIdentity.properties.clientId
            }
            {
              name: 'SERVICE_B_URL'
              value: 'https://${verifierApp.properties.configuration.ingress.fqdn}'
            }
            {
              name: 'AZURE_COSMOS_ENDPOINT'
              value: cosmosAccount.properties.documentEndpoint
            }
            {
              name: 'AZURE_COSMOS_DATABASE'
              value: 'vericall'
            }
            {
              name: 'AZURE_COSMOS_CONTAINER'
              value: 'audits'
            }
            {
              name: 'AZURE_STORAGE_ACCOUNT_URL'
              value: storageAccount.properties.primaryEndpoints.blob
            }
            {
              name: 'AZURE_STORAGE_CONTAINER'
              value: 'vericall-vault'
            }
            {
              name: 'AZURE_ALLOW_GUEST_TOKENS'
              value: 'true'
            }
            {
              name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
              value: appInsights.properties.ConnectionString
            }
            {
              name: 'GEMINI_API_KEY'
              secretRef: 'gemini-api-key'
            }
            {
              name: 'INTERNAL_TASK_SECRET'
              secretRef: 'internal-task-secret'
            }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 6
      }
    }
  }
}

// ---------------------------------------------------------------------------
// 7. Azure Static Web App (Free Tier) for Editorial Sheet Frontend
// ---------------------------------------------------------------------------
resource staticWebApp 'Microsoft.Web/staticSites@2023-12-01' = {
  name: staticWebAppName
  location: staticWebAppLocation
  sku: {
    name: 'Free'
    tier: 'Free'
  }
  properties: {
    stagingEnvironmentPolicy: 'Enabled'
    allowConfigFileUpdates: true
  }
}

output staticWebAppName string = staticWebApp.name
output staticWebAppHostname string = staticWebApp.properties.defaultHostname
output staticWebAppUrl string = 'https://${staticWebApp.properties.defaultHostname}'
output orchestratorUrl string = 'https://${orchestratorApp.properties.configuration.ingress.fqdn}'
output orchestratorHost string = orchestratorApp.properties.configuration.ingress.fqdn
output verifierInternalUrl string = 'https://${verifierApp.properties.configuration.ingress.fqdn}'
output acrLoginServer string = acr.properties.loginServer
output cosmosEndpoint string = cosmosAccount.properties.documentEndpoint
output storageAccountUrl string = storageAccount.properties.primaryEndpoints.blob
