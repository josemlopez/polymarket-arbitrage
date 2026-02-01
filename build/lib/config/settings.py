"""Application settings using pydantic-settings."""

from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    # Database
    db_host: str = Field(default="localhost")
    db_port: int = Field(default=5432)
    db_name: str = Field(default="polymarket")
    db_user: str = Field(default="postgres")
    db_password: str = Field(default="postgres")

    # Polymarket API
    polymarket_api_url: str = Field(default="https://gamma-api.polymarket.com")
    polymarket_clob_url: str = Field(default="https://clob.polymarket.com")

    # Arbitrage detection
    threshold_low: float = Field(default=0.98)
    threshold_high: float = Field(default=1.02)
    dust_threshold: float = Field(default=0.02)

    # Paper trading
    initial_balance: float = Field(default=10000.0)

    @property
    def database_url(self) -> str:
        """Construct the async database URL."""
        return f"postgresql+asyncpg://{self.db_user}:{self.db_password}@{self.db_host}:{self.db_port}/{self.db_name}"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
