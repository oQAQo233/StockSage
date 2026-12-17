"""One database and explicit model capabilities; no provider or model defaults."""
from dataclasses import dataclass, field
import os
from pathlib import Path
from urllib.parse import urlparse


@dataclass(frozen=True)
class ModelConfig:
    base_url: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    json_output: bool = False
    tool_calling: bool = False
    timeout: float = 30
    retries: int = 2
    max_tokens: int = 2048
    session_id: str = ""

    def __post_init__(self):
        if self.timeout <= 0 or not 0 <= self.retries <= 5 or self.max_tokens < 1:
            raise ValueError("Invalid model limits")
        if self.base_url:
            url = urlparse(self.base_url)
            if url.username or url.password or url.query or url.fragment:
                raise ValueError("Credentials/query may not be embedded in model URL")
            if url.scheme != "https" and not (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}):
                raise ValueError("Model endpoint requires HTTPS (or local HTTP)")

    @property
    def configured(self):
        return bool(self.base_url and self.model and
                    (self.api_key or urlparse(self.base_url).hostname in {"localhost", "127.0.0.1", "::1"}))


@dataclass(frozen=True)
class AppConfig:
    database: Path = Path("data/knowledge_base/tushare.sqlite3")
    artifacts: Path | None = None
    model: ModelConfig = field(default_factory=ModelConfig)
    max_rounds: int = 20
    max_documents: int = 30
    max_chars: int = 12000
    max_usage_tokens: int = 20000
    max_seconds: float = 120
    market_mode: str = "full"

    def __post_init__(self):
        object.__setattr__(self, "database", Path(self.database).resolve())
        if self.market_mode not in {"full", "daily-only"}:
            raise ValueError("market_mode must be full or daily-only")
        object.__setattr__(self, "artifacts", Path(self.artifacts or self.database.parent / "research_artifacts").resolve())
        if min(self.max_rounds, self.max_documents, self.max_chars, self.max_usage_tokens, self.max_seconds) <= 0:
            raise ValueError("All budgets must be positive")

    @classmethod
    def from_env(cls, **overrides):
        # Read existing .env without importing provider-specific model defaults.
        from stocksage.news_knowledge.config import load_dotenv, ROOT
        load_dotenv(ROOT / ".env")
        def get(name, default=""):
            return os.getenv("STOCKSAGE_" + name, os.getenv("NEWSKG_" + name, default))
        model = ModelConfig(base_url=get("LLM_BASE_URL"), model=get("LLM_MODEL"), api_key=get("LLM_API_KEY"),
            json_output=get("LLM_JSON_OUTPUT", "false").lower() == "true",
            tool_calling=get("LLM_TOOL_CALLING", "false").lower() == "true",
            timeout=float(get("LLM_TIMEOUT", "30")), retries=int(get("LLM_RETRIES", "2")),
            max_tokens=int(get("LLM_MAX_TOKENS", "2048")), session_id=get("LLM_SESSION_ID"))
        limits = {key:cast(os.getenv("STOCKSAGE_"+key.upper(),default)) for key,cast,default in
                  [("max_rounds",int,"20"),("max_documents",int,"30"),("max_chars",int,"12000"),
                   ("max_usage_tokens",int,"20000"),("max_seconds",float,"120")]}
        artifacts = os.getenv("STOCKSAGE_ARTIFACTS")
        return cls(**{**dict(database=Path(os.getenv("STOCKSAGE_DATABASE", "data/knowledge_base/tushare.sqlite3")),
                            artifacts=Path(artifacts) if artifacts else None,model=model,
                            market_mode=os.getenv("STOCKSAGE_MARKET_MODE", "full")), **limits, **overrides})
