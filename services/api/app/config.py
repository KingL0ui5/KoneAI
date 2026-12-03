from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_api_key: str = ""
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "openai/gpt-4o-mini"

    keenable_api_key: str = ""

    creem_api_key: str = ""
    creem_webhook_secret: str = ""
    creem_api_url: str = "https://test-api.creem.io"
    creem_product_robot_pack: str = ""
    creem_product_retrain: str = ""

    session_secret: str = "dev-only-change-me"
    web_url: str = "http://localhost:4321"
    public_api_url: str = "http://localhost:8000"
    data_dir: str = "data"


@lru_cache
def settings() -> Settings:
    return Settings()


def is_real(key: str) -> bool:
    """False for empty values and the placeholders shipped in .env.example."""
    k = key.strip().lower()
    return bool(k) and "placeholder" not in k and not k.endswith("...")
