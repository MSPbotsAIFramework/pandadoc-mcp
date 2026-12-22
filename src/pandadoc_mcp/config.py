from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Non-credential configuration only.

    The PandaDoc API key is never a setting: it arrives per request in the
    X-PandaDoc-Api-Key header (see middleware.py) and is never read from the
    environment or a config file (SOP §3.1).
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # tolerate unknown env vars injected by the runtime (SOP §1.2)
    )

    mcp_http_host: str = "0.0.0.0"
    mcp_http_port: int = 8080
    base_url: str = "https://api.pandadoc.com/public/v1"
    # Origin for the spec-generated tools, whose paths already carry /public/v1, /public/v2 or /public/beta.
    api_origin: str = "https://api.pandadoc.com"


def get_settings() -> Settings:
    return Settings()
