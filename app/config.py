from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DEMO_DIR = Path(__file__).resolve().parent / "demo" / "northline"
STATIC_DIR = Path(__file__).resolve().parent / "static"
FRONTEND_DIR = ROOT / "frontend"
DOCS_DIR = ROOT / "docs"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    xai_api_key: str = ""
    model_reasoning_high: str = "grok-4.6"
    model_reasoning_fast: str = "grok-4.5"
    model_realtime_voice: str = "grok-4.5"
    host: str = "127.0.0.1"
    port: int = 8000
    max_pages: int = 30
    max_agent_iters: int = 3
    db_path: Path = DATA_DIR / "sales_rag.db"

    @property
    def llm_enabled(self) -> bool:
        return bool(self.xai_api_key.strip())

    def alias_model(self, alias: str) -> str:
        mapping = {
            "reasoning-high": self.model_reasoning_high,
            "reasoning-fast": self.model_reasoning_fast,
            "realtime-voice": self.model_realtime_voice,
            "embed-default": "local-hash",
            "vision-default": self.model_reasoning_fast,
        }
        return mapping.get(alias, self.model_reasoning_fast)


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
