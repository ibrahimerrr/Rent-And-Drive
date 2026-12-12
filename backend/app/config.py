from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or Azure Key Vault references."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"  # "local" or "cloud"
    allowed_origins: str = "http://localhost:5500,http://127.0.0.1:5500,http://localhost:8000"

    # Microsoft Entra ID authentication
    entra_tenant_id: str = ""
    entra_client_id: str = ""
    allow_local_demo_auth: bool = True

    # Azure Cosmos DB (used when app_env == "cloud")
    cosmos_endpoint: str = ""
    cosmos_key: str = ""  # Injected via Azure Container Apps Key Vault secret reference
    cosmos_database_name: str = "drivebook"
    cosmos_container_name: str = "bookings"

    # Local SQLite path (used when app_env == "local")
    local_db_path: str = "backend/local_data/drivebook.db"
    local_storage_dir: str = "backend/local_data/uploads"

    # Google Cloud Storage (private bucket, used when app_env == "cloud")
    gcs_bucket_name: str = ""
    gcp_sa_key_json: str = ""  # Injected via Azure Container Apps Key Vault secret reference

    # Shared secret between GCP Cloud Run Function and Azure Backend webhook
    webhook_secret: str = "local-dev-webhook-secret"

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
