from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Reads settings from environment variables (or backend/.env in development)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Seoul Open Data Plaza keys. Server-side only: never sent to the browser.
    seoul_realtime_api_key: str = ""
    seoul_openapi_key: str = ""

    database_url: str = "postgresql://localhost:5432/stop_subway_delay"

    # Comma-separated origins allowed to call the API (service domain + Vercel previews).
    cors_origins: str = "http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
