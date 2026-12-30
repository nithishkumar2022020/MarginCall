"""Centralized configuration for VeriCall Orchestrator (Service A)."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_repo_root() -> Path:
    """Locate repository root whether running from repo root, service_a_orchestrator, or /app."""
    here = Path(__file__).resolve()
    # orchestrator/config.py -> service_a_orchestrator -> repo_root
    service_dir = here.parent.parent
    repo_candidate = service_dir.parent
    if (repo_candidate / "shared").exists() or (repo_candidate / "datasets").exists():
        return repo_candidate
    if (service_dir / "datasets").exists():
        return service_dir
    return repo_candidate


def _load_infra_manifest(repo_root: Path) -> dict[str, Any]:
    """Load ../infra/infra_manifest.json if present."""
    candidates = [
        repo_root / "infra" / "infra_manifest.json",
        Path("/app/infra/infra_manifest.json"),
    ]
    for path in candidates:
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                continue
    return {}


class Settings(BaseSettings):
    """Service A runtime configuration backed by environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    SERVICE_NAME: str = "vericall-orchestrator"
    PORT: int = 8080
    CLOUD_PROVIDER: Literal["gcp", "azure"] = Field(default="gcp")

    GCP_PROJECT_ID: str = Field(default="gemini-sprints26hyd-1328")
    GCP_REGION: str = Field(default="us-central1")
    GEMINI_LOCATION: str = Field(default="global")
    LIVE_LOCATION: str = Field(default="us-central1")
    GOOGLE_GENAI_USE_ENTERPRISE: bool = Field(default=True)
    GEMINI_API_KEY: str = Field(default="")

    # Azure Multi-Cloud Target Settings (CLOUD_PROVIDER=azure)
    AZURE_COSMOS_ENDPOINT: str = Field(default="")
    AZURE_COSMOS_KEY: str = Field(default="")
    AZURE_COSMOS_DATABASE: str = Field(default="vericall")
    AZURE_COSMOS_CONTAINER: str = Field(default="audits")
    AZURE_STORAGE_CONNECTION_STRING: str = Field(default="")
    AZURE_STORAGE_ACCOUNT_URL: str = Field(default="")
    AZURE_STORAGE_CONTAINER: str = Field(default="vericall-vault")
    AZURE_SEARCH_ENDPOINT: str = Field(default="")
    AZURE_SEARCH_KEY: str = Field(default="")
    AZURE_SEARCH_INDEX: str = Field(default="quarterly-corpus")
    AZURE_CONTENT_SAFETY_ENDPOINT: str = Field(default="")
    AZURE_CONTENT_SAFETY_KEY: str = Field(default="")
    AZURE_SERVICE_BUS_CONNECTION_STRING: str = Field(default="")
    AZURE_SERVICE_BUS_QUEUE: str = Field(default="vericall-heavy-audits")
    AZURE_ENTRA_TENANT_ID: str = Field(default="")
    AZURE_ENTRA_CLIENT_ID: str = Field(default="")
    AZURE_SERVICE_B_SCOPE: str = Field(default="")
    AZURE_ALLOW_GUEST_TOKENS: bool = Field(default=True)
    APPLICATIONINSIGHTS_CONNECTION_STRING: str = Field(default="")

    @field_validator("CLOUD_PROVIDER", mode="before")
    @classmethod
    def _normalize_cloud_provider(cls, value: Any) -> Any:
        if value is None:
            return "gcp"
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return cleaned or "gcp"
        return value

    # Canonical Gemini Models (Dec 2026 Verified Stack)
    EXTRACTION_MODEL: str = Field(default="gemini-4-neon")
    REASONING_MODEL: str = Field(default="gemini-4-carbon")
    EXPLICIT_CACHE_MODEL: str = Field(default="gemini-3.8-flash")
    LIVE_MODEL: str = Field(default="gemini-3.8-live")
    EMBEDDING_MODEL: str = Field(default="gemini-embedding-2")
    EMBEDDING_DIM: int = Field(default=768)

    # Storage, Warehouse, Tasks & Security
    GCS_VAULT_BUCKET: str = Field(default="gemini-sprints26hyd-1328-vericall-vault")
    FIRESTORE_COLLECTION: str = Field(default="audits")
    BIGQUERY_DATASET: str = Field(default="vericall_warehouse")
    BIGQUERY_TABLE: str = Field(default="quarterly_corpus")
    CLOUD_TASKS_QUEUE: str = Field(default="vericall-heavy-audits")

    SERVICE_B_URL: str = Field(default="http://localhost:8081")
    ORCHESTRATOR_PUBLIC_URL: str = Field(default="")
    INTERNAL_TASK_SECRET: str = Field(default="vericall-internal-task-v1")

    MODEL_ARMOR_TEMPLATE: str = Field(default="")
    ENABLE_CLOUD_DLP: bool = Field(default=True)
    ENABLE_CLOUD_TRACE: bool = Field(default=False)

    # Execution & Test Controls
    VERICALL_USE_MEMORY_STORE: bool = Field(default=False)
    VERICALL_SKIP_GCS_UPLOAD: bool = Field(default=False)
    ADK_EVAL_MODE: bool = Field(default=False)

    FAST_MAX_CRITIC_ITERATIONS: int = Field(default=2)
    THOROUGH_MAX_CRITIC_ITERATIONS: int = Field(default=3)

    @property
    def effective_use_enterprise(self) -> bool:
        """Resolve whether Enterprise Vertex AI or BYOK AI Studio API-key mode is active."""
        if "GOOGLE_GENAI_USE_ENTERPRISE" in self.model_fields_set:
            return bool(self.GOOGLE_GENAI_USE_ENTERPRISE)
        raw_env_ent = os.environ.get("GOOGLE_GENAI_USE_ENTERPRISE", "").strip().lower()
        if raw_env_ent in ("true", "1", "yes", "on"):
            return True
        if raw_env_ent in ("false", "0", "no", "off"):
            return False
        if self.CLOUD_PROVIDER == "azure":
            return False
        has_api_key = bool(
            self.GEMINI_API_KEY.strip()
            or os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip()
        )
        if has_api_key:
            return False
        return True

    @model_validator(mode="after")
    def _normalize_byok_enterprise_mode(self) -> Self:
        if (
            "GOOGLE_GENAI_USE_ENTERPRISE" not in self.model_fields_set
            and not self.effective_use_enterprise
        ):
            object.__setattr__(self, "GOOGLE_GENAI_USE_ENTERPRISE", False)
        return self

    @property
    def repo_root(self) -> Path:
        return _find_repo_root()

    @property
    def datasets_dir(self) -> Path:
        env_dir = os.getenv("VERICALL_DATASETS_DIR", "").strip()
        if env_dir:
            return Path(env_dir)
        for candidate in (
            self.repo_root / "datasets",
            Path("/app/datasets"),
            Path(__file__).resolve().parent.parent / "datasets",
        ):
            if candidate.exists():
                return candidate
        return self.repo_root / "datasets"

    @property
    def local_media_cache_dir(self) -> Path:
        path = Path(os.getenv("VERICALL_MEDIA_CACHE_DIR", "/tmp/vericall_media"))
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_model_armor_template(self) -> str:
        """Resolve Model Armor template resource path from env or infra_manifest.json."""
        explicit = self.MODEL_ARMOR_TEMPLATE.strip() or os.getenv("MODEL_ARMOR_TEMPLATE", "").strip()
        if explicit:
            if explicit.startswith("projects/"):
                return explicit
            return f"projects/{self.GCP_PROJECT_ID}/locations/{self.GCP_REGION}/templates/{explicit}"

        manifest = _load_infra_manifest(self.repo_root)
        for key in ("model_armor_template", "modelArmorTemplate", "MODEL_ARMOR_TEMPLATE"):
            val = manifest.get(key)
            if isinstance(val, str) and val.strip():
                clean = val.strip()
                if clean.startswith("projects/"):
                    return clean
                return f"projects/{self.GCP_PROJECT_ID}/locations/{self.GCP_REGION}/templates/{clean}"
        nested = manifest.get("model_armor") or manifest.get("modelArmor")
        if isinstance(nested, dict):
            for subkey in ("template", "template_name", "name", "resource_name"):
                val = nested.get(subkey)
                if isinstance(val, str) and val.strip():
                    clean = val.strip()
                    if clean.startswith("projects/"):
                        return clean
                    return (
                        f"projects/{self.GCP_PROJECT_ID}/locations/{self.GCP_REGION}/templates/{clean}"
                    )
        return ""

    @property
    def bigquery_table_fqn(self) -> str:
        return f"{self.GCP_PROJECT_ID}.{self.BIGQUERY_DATASET}.{self.BIGQUERY_TABLE}"


def configure_genai_environment(settings: Settings | None = None) -> Settings:
    """Propagate Google GenAI Enterprise or BYOK API-key environment defaults for ADK & genai.Client."""
    cfg = settings or get_settings()
    use_ent = cfg.effective_use_enterprise
    if use_ent:
        os.environ.setdefault("GOOGLE_CLOUD_PROJECT", cfg.GCP_PROJECT_ID)
        os.environ.setdefault("GOOGLE_CLOUD_LOCATION", cfg.GEMINI_LOCATION)
        os.environ.setdefault(
            "GOOGLE_GENAI_USE_ENTERPRISE",
            "true" if cfg.GOOGLE_GENAI_USE_ENTERPRISE else "false",
        )
    else:
        os.environ["GOOGLE_GENAI_USE_ENTERPRISE"] = "false"
        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "false"
        api_key = cfg.GEMINI_API_KEY.strip()
        if api_key and not os.environ.get("GEMINI_API_KEY", "").strip():
            os.environ["GEMINI_API_KEY"] = api_key
        elif (
            cfg.CLOUD_PROVIDER == "azure"
            and (cfg.VERICALL_USE_MEMORY_STORE or cfg.ADK_EVAL_MODE)
            and not os.environ.get("GEMINI_API_KEY", "").strip()
            and not os.environ.get("GOOGLE_API_KEY", "").strip()
        ):
            os.environ["GEMINI_API_KEY"] = "vericall-memory-store-offline"
    if cfg.APPLICATIONINSIGHTS_CONNECTION_STRING.strip():
        os.environ.setdefault(
            "APPLICATIONINSIGHTS_CONNECTION_STRING",
            cfg.APPLICATIONINSIGHTS_CONNECTION_STRING.strip(),
        )
    os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")
    return cfg


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance (call get_settings.cache_clear() in tests if mutating env)."""
    return Settings()
