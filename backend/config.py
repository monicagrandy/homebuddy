import logging
import os
import sys
from functools import cached_property

from dotenv import load_dotenv
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from langchain_openai import ChatOpenAI
    from openai import OpenAI

load_dotenv()

def get_logger(name: str) -> logging.Logger:
    """Create a module-level logger with a readable format."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(name)-18s | %(levelname)-7s | %(message)s",
                              datefmt="%H:%M:%S")
        )
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger

logger = get_logger(__name__)

def bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _csv_env(name: str) -> tuple[str, ...]:
    value = os.getenv(name)
    if not value:
        return tuple()
    return tuple(dict.fromkeys(item.strip() for item in value.split(",") if item.strip()))

class Settings:
    openai_model = os.getenv("OPENAI_MODEL", "gpt-6-luna")
    workflow_openai_model = os.getenv("OPENAI_WORKFLOW_MODEL", "gpt-6-sol")
    testing_openai_model = (
        os.getenv("OPENAI_TESTING_MODEL")
        or os.getenv("TESTING_OPENAI_MODEL")
        or "gpt-6-sol"
    )
    moderation_model = os.getenv("OPENAI_MODERATION_MODEL", "omni-moderation-latest")
    openai_key = os.getenv("OPENAI_API_KEY") or os.getenv("OPENAI_KEY", "")
    database_url = os.getenv("DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/home_buddy")
    cognito_region = os.getenv("COGNITO_REGION", "")
    cognito_user_pool_id = os.getenv("COGNITO_USER_POOL_ID", "")
    cognito_app_client_id = os.getenv("COGNITO_APP_CLIENT_ID", "")
    # Public (no secret) app clients for the native apps, e.g. Android and later iOS.
    cognito_mobile_app_client_ids = _csv_env("COGNITO_MOBILE_APP_CLIENT_IDS")
    cognito_issuer = os.getenv("COGNITO_ISSUER", "")
    cognito_jwks_url = os.getenv("COGNITO_JWKS_URL", "")
    cognito_app_client_secret = os.getenv("COGNITO_APP_CLIENT_SECRET")
    cognito_domain = os.getenv("COGNITO_DOMAIN", "")
    cognito_redirect_uri = os.getenv("COGNITO_REDIRECT_URI", "")
    cognito_logout_redirect_uri = os.getenv("COGNITO_LOGOUT_REDIRECT_URI", "")
    cognito_allowed_groups = _csv_env("COGNITO_ALLOWED_GROUPS")
    presidio_spacy_model = os.getenv("PRESIDIO_SPACY_MODEL", "en_core_web_sm")
    warm_runtime_on_startup = bool_env("WARM_RUNTIME_ON_STARTUP", True)
    home_operations_enabled = bool_env("HOME_OPERATIONS_ENABLED", False)
    vector_store_provider = os.getenv("VECTOR_STORE_PROVIDER", "pgvector")
    chroma_db_dir = os.getenv("CHROMA_DB_DIR", "chroma_db")
    embedding_dimensions = _int_env("EMBEDDING_DIMENSIONS", 1536)
    serpapi_api_key = os.getenv("SERPAPI_API_KEY", "")
    serpapi_api_url = os.getenv("SERPAPI_API_URL", "https://serpapi.com/search")
    contractor_search_provider = os.getenv("CONTRACTOR_SEARCH_PROVIDER", "serpapi").strip().lower()
    langsmith_tracing = bool_env("LANGCHAIN_TRACING_V2", True)
    contractor_suggestion_limit = _int_env("CONTRACTOR_SUGGESTION_LIMIT", 3)
    contractor_search_monthly_limit = _int_env("CONTRACTOR_SEARCH_MONTHLY_LIMIT", 10)
    openai_max_retries = _int_env("OPENAI_MAX_RETRIES", 2)
    environment = os.getenv("ENVIRONMENT", "development").strip().lower()
    # Host headers the API answers to; empty means any (local development).
    allowed_hosts = _csv_env("ALLOWED_HOSTS")
    agent_allowed_origins = _csv_env("AGENT_ALLOWED_ORIGINS") or ("https://api.homebuddy.chat",)
    agent_requests_per_minute = _int_env("AGENT_REQUESTS_PER_MINUTE", 60)
    rate_limit_queries_per_minute = _int_env("RATE_LIMIT_QUERIES_PER_MINUTE", 10)
    rate_limit_documents_per_minute = _int_env("RATE_LIMIT_DOCUMENTS_PER_MINUTE", 10)
    db_pool_size = _int_env("DB_POOL_SIZE", 10)
    # Runs queued indexing jobs in a background thread of the backend process.
    document_jobs_enabled = bool_env("DOCUMENT_JOBS_ENABLED", True)
    max_upload_bytes = _int_env("MAX_UPLOAD_MB", 50) * 1024 * 1024
    # Chats with no activity for this many days are deleted; 0 keeps them forever.
    conversation_retention_days = _int_env("CONVERSATION_RETENTION_DAYS", 90)
    # Daily housekeeping thread (retention, old job cleanup).
    maintenance_enabled = bool_env("MAINTENANCE_ENABLED", True)
    # Oldest app version the API still supports; older apps ask the user to update.
    min_android_version = os.getenv("MIN_ANDROID_VERSION", "1.0.0")
    db_max_overflow = _int_env("DB_MAX_OVERFLOW", 20)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"
    # Preserve the public website's isolated demo and its visitor budgets.
    demo_household_id = _int_env("DEMO_HOUSEHOLD_ID", 0)
    demo_queries_per_minute = _int_env("DEMO_QUERIES_PER_MINUTE", 3)
    demo_queries_per_visitor_per_day = _int_env("DEMO_QUERIES_PER_VISITOR_PER_DAY", 20)
    demo_queries_per_day = _int_env("DEMO_QUERIES_PER_DAY", 300)
    reasoning_effort = "none"

    def _build_chat_model(self, *, model: str, temperature: float) -> "ChatOpenAI":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model,
            temperature=temperature,
            api_key=self.openai_key,
            max_retries=self.openai_max_retries,
            reasoning_effort=self.reasoning_effort
        )

    @cached_property
    def llm(self) -> "ChatOpenAI":
        return self._build_chat_model(model=self.openai_model, temperature=0.3)

    @cached_property
    def workflow_llm(self) -> "ChatOpenAI":
        return self._build_chat_model(model=self.workflow_openai_model, temperature=0.3)

    @cached_property
    def judge_llm(self) -> "ChatOpenAI":
        return self._build_chat_model(model=self.testing_openai_model, temperature=0.0)

    @cached_property
    def openai_client(self) -> "OpenAI":
        from openai import OpenAI

        return OpenAI(api_key=self.openai_key)

settings = Settings()
