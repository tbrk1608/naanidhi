from decimal import Decimal
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = (
        "postgresql+psycopg://vaultflow:vaultflow_local_change_me@db:5432/vaultflow"
    )
    vaultflow_secret_key: str = (
        "change-this-to-a-random-32-byte-hex-string-for-local-use"
    )
    vaultflow_passphrase: str = ""
    default_display_currency: str = "USD"
    default_usd_to_inr_rate: Decimal = Decimal("86.50")
    ollama_base_url: str = "http://host.docker.internal:11434"
    ollama_model: str = "qwen2.5:7b"
    imports_dir: str = "/data/imports"
    auto_seed_demo: bool = True


settings = Settings()
