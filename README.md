# Rent & Drive — Multi-Cloud Car Rental & Verification System

**Rent & Drive** is a lightweight, end-to-end car rental booking web application built on a **multi-cloud architecture spanning Microsoft Azure and Google Cloud Platform (GCP)**. Users sign in with **Microsoft Entra ID**, browse available cars, check date-overlap availability, create a multi-day booking, and upload their **driver's license** and **selfie** for automated cross-cloud verification.

- **Demo Video:** https://www.youtube.com/watch?v=rIr1B4GhGkM
- **Repository:** https://github.com/ibrahimerrr/Rent-And-Drive

---

## Architecture Diagram

```mermaid
flowchart LR
    User["Browser User"]
    Entra["Microsoft Entra ID<br/>(OIDC / JWT Auth)"]
    GA4["Google Analytics 4<br/>(Custom Events)"]

    subgraph Azure["Microsoft Azure"]
        SWA["Azure Static Web Apps<br/>(Free Tier Frontend)"]
        ACA["Azure Container Apps<br/>(FastAPI Backend, Scale-to-Zero)"]
        Cosmos["Azure Cosmos DB<br/>(Serverless NoSQL)"]
        AKV["Azure Key Vault<br/>(Secrets via Managed Identity)"]
    end

    subgraph GCP["Google Cloud Platform"]
        GCS["Cloud Storage<br/>(Private Bucket)"]
        Fn["Cloud Run Function 2nd Gen<br/>(Eventarc: object.finalized)"]
        GSM["Google Secret Manager<br/>(Webhook Secret)"]
    end

    User -->|"1. Sign in (MSAL)"| Entra
    User -->|"2. Track events"| GA4
    User -->|"3. Browse & Book"| SWA
    SWA -->|"4. HTTPS + Bearer JWT"| ACA
    ACA -->|"Validate JWKS"| Entra
    ACA -->|"Read/Write Bookings"| Cosmos
    ACA -->|"Read Secrets (Managed Identity)"| AKV
    ACA -->|"5. Upload License & Selfie"| GCS
    GCS -->|"6. Trigger on Upload Event"| Fn
    Fn -->|"Read Webhook Secret"| GSM
    Fn -->|"7. POST /api/webhooks/document-processed"| ACA
```

---

## Multi-Cloud Component Breakdown & Rationale

| Component | Service | Cloud Provider | Why This Provider & Service? |
| :--- | :--- | :--- | :--- |
| **Web Interface** | Azure Static Web Apps (Free) | **Azure** | Zero-cost global static hosting with built-in HTTPS and simple GitHub Actions deployment. |
| **Authentication** | Microsoft Entra ID | **Azure** | Native Microsoft identity provider; frontend acquires ID token via MSAL.js and FastAPI validates RS256 signatures against Entra JWKS. |
| **Backend API** | Azure Container Apps (Consumption) | **Azure** | Runs our containerized Python FastAPI API with `min_replicas = 0` (scales to zero when idle) and native Managed Identity integration with Key Vault. |
| **Database** | Azure Cosmos DB (Serverless NoSQL) | **Azure** | Pay-per-request serverless NoSQL database with zero idle cost and no always-on compute billing. |
| **Object Storage** | Google Cloud Storage (Private Bucket) | **GCP** | Driver's licenses and selfies are sensitive personal documents, stored with `public_access_prevention = "enforced"` and uniform bucket-level access. |
| **Serverless Function** | Cloud Run Functions 2nd Gen (Python 3.12) | **GCP** | Event-driven via Eventarc (`google.cloud.storage.object.v1.finalized`), **not HTTP-triggered**. Inspects uploaded bytes (format, size, dimensions, SHA-256) and notifies the Azure backend via webhook. |
| **Secrets Management** | Azure Key Vault + Google Secret Manager | **Both** | Zero secrets in code, Git history, or plain app settings. Azure Container Apps uses Managed Identity Key Vault references; GCP Cloud Run Function mounts `WEBHOOK_SECRET` directly from Secret Manager. |
| **Analytics** | Google Analytics 4 (GA4) | **Google** | Tracks page views and custom events (`booking_created`, `upload_verification_doc`) verifiable in GA4 Real-Time view. |
| **Infrastructure as Code** | Terraform (`infra/azure`, `infra/gcp`) | **Both** | Separate remote-state stacks for each cloud (`azurerm` Blob Storage and `gcs` bucket). |
| **CI/CD** | GitHub Actions + OIDC | **GitHub** | Passwordless OIDC authentication to Azure and GCP; PRs run `pytest`, `ruff`, and `terraform plan`; merges to `main` build Docker image, run `terraform apply`, and deploy the frontend. |

---

## Cross-Cloud Communication Flow

1. User authenticates via **Microsoft Entra ID** and creates a car booking on **Azure** (`status = PENDING_VERIFICATION`).
2. User uploads their **driver's license** and **selfie** through the **Azure Container Apps** API.
3. The Azure backend retrieves the shared webhook secret from **Azure Key Vault** (via User-Assigned Managed Identity) and forwards both files to the keyless GCP upload ingress (`rentdrive-upload-doc`), which writes them into the private **Google Cloud Storage** bucket (`bookings/<booking_id>/<doc_type>_...`) without any static GCP Service Account JSON keys.
4. Each upload automatically triggers the **GCP Cloud Run Function (2nd Gen)** (`rentdrive-verify-doc`) via Eventarc (`google.cloud.storage.object.v1.finalized`).
5. The function downloads the private object, validates its magic bytes/size/SHA-256 hash, reads `WEBHOOK_SECRET` from **Google Secret Manager**, and sends an authenticated webhook request back to the **Azure Container Apps** API (`/api/webhooks/document-processed`).
6. Once both `driver_license` and `selfie` are verified, the Azure backend automatically updates the booking in **Azure Cosmos DB** to `CONFIRMED`.

---

## Resources Created Manually (Bootstrap Prerequisites)

All application cloud resources are provisioned via Terraform (`infra/azure` and `infra/gcp`). Only the following one-time account-level bootstrap prerequisites were created manually before running Terraform:

| Resource | Provider | Justification |
| :--- | :--- | :--- |
| **Budget Alerts (\$5 limit)** | Azure & GCP | Account-level billing safeguards created before provisioning any infrastructure. |
| **Terraform Remote State Storage** | Azure Blob Container & GCS Bucket | Classic IaC chicken-and-egg prerequisite: remote state backends must exist before `terraform init` can store state files. |
| **GitHub Actions OIDC Trust** | Azure Federated Credential & GCP Workload Identity Federation | Enables passwordless CI/CD authentication from GitHub Actions without storing static cloud keys in GitHub Secrets. |
| **Entra ID App Registration** | Microsoft Entra ID | Identity tenant configuration (SPA redirect URI for `localhost` and Azure Static Web App) managed outside the application resource group. |
| **GA4 Property & Web Stream** | Google Analytics | SaaS analytics property providing the public `G-XXXXXXXXXX` Measurement ID. |

---

## Running Locally (Zero Cloud Cost)

Only **Python 3.11+** is required locally (SQLite and a local async event simulator replace Cosmos DB and GCP Functions automatically when `APP_ENV=local`):

```powershell
powershell -ExecutionPolicy Bypass -File .\run_local.ps1
```

- **Frontend:** `http://127.0.0.1:5500`
- **Backend Swagger UI:** `http://127.0.0.1:8000/docs`

### Running Automated Tests

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\pytest.exe -v backend\tests

$env:PYTHONPATH = "gcp-function"
.\.venv\Scripts\pytest.exe -v gcp-function\tests
```

---

## Deploying & Destroying via CI/CD (GitHub Actions + OIDC)

### Required GitHub Repository Variables (`Settings -> Secrets and variables -> Actions -> Variables`)
- `DEPLOY_ENABLED`: `true`
- `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`
- `AZURE_LOCATION` (e.g. `westeurope`), `AZURE_SWA_LOCATION` (e.g. `westeurope`)
- `AZURE_TF_STATE_RG`, `AZURE_TF_STATE_SA`, `AZURE_TF_STATE_CONTAINER`
- `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`
- `GCP_PROJECT_ID`, `GCP_REGION` (e.g. `europe-west1`)
- `GCP_WIF_PROVIDER`, `GCP_TERRAFORM_SA`, `GCP_TF_STATE_BUCKET`
- `GA4_MEASUREMENT_ID` (e.g. `G-XXXXXXXXXX`)

### Required GitHub Repository Secret (`Settings -> Secrets and variables -> Actions -> Secrets`)
- `WEBHOOK_SECRET`: A random high-entropy string shared between Azure Key Vault and Google Secret Manager.

### Deployment Workflow
1. **Pull Request -> `main`:** `.github/workflows/pr-checks.yml` runs `ruff`, `pytest`, and `terraform plan` on both GCP and Azure via OIDC.
2. **Merge to `main`:** `.github/workflows/deploy.yml` builds & pushes the FastAPI Docker image to GHCR, runs `terraform apply` on GCP and Azure, wires the GCP Function to the live Azure Container App URL, and deploys `frontend/` to Azure Static Web Apps.
3. **Teardown (`terraform destroy`):** Trigger `.github/workflows/destroy.yml` manually from the GitHub Actions tab and type `destroy` to remove all Azure and GCP resources cleanly.

---

## Cost Estimate & Actual Cost

All chosen services use free tiers or scale-to-zero serverless pricing (no VMs, no NAT gateways, no managed Kubernetes clusters):

| Service | Pricing Tier | Estimated Cost (1–2 Day Demo) |
| :--- | :--- | :--- |
| Azure Static Web Apps | Free Tier | \$0.00 |
| Azure Container Apps | Consumption (180k vCPU-s & 2M req/mo free, `min_replicas = 0`) | \$0.00 |
| Azure Cosmos DB | Serverless (pay-per-RU, ~100 demo requests) | < \$0.01 |
| Azure Key Vault | Standard (\$0.03 per 10,000 operations) | < \$0.01 |
| GCP Cloud Storage | Always Free (5 GB) | \$0.00 |
| GCP Cloud Run Functions (2nd Gen) | Always Free (2M invocations/mo, `min_instances = 0`) | \$0.00 |
| Google Secret Manager | Always Free (6 active secret versions) | \$0.00 |
| Google Analytics 4 | Free | \$0.00 |
| **Total Estimated Cost** | | **~ \$0.00 – \$0.05** *(well under \$30 limit)* |

### Actual Cost Screenshots

- **Microsoft Azure Actual Cost:** `< $0.01` (`$0.18` monthly forecast across `rentdrive-rg` and `rentdrive-tfstate-rg`)

![Azure Actual Cost](docs/costs/azure-cost.png)

- **Google Cloud Actual Cost:** `TRY 0.00` (`$0.00` — `TRY 0.03` Cloud Run Functions usage fully covered by Free Tier savings)

![Google Cloud Actual Cost](docs/costs/gcp-cost.png)

---

## Author & Contribution

Individual project by **İbrahim** (`@ibrahimerrr`): full-stack application design, FastAPI backend, event-triggered GCP Cloud Run Function, frontend UI with Microsoft Entra ID & GA4, Azure & GCP Terraform stacks, and GitHub Actions OIDC CI/CD pipelines.
