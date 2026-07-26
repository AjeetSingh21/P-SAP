"""Settings.

``BaseSettings`` moved out of pydantic itself at v2 and into ``pydantic-settings``, so the
old ``from pydantic import BaseSettings`` raised on import and took the whole app with it.

``SECRET_KEY`` also had no default while nothing supplied one — not docker-compose, not a
committed ``.env`` — so even after the import was fixed, constructing ``Settings()`` failed
validation at startup. It gets a development default here. That default is fine for a demo
on localhost and must not be used anywhere real, so it says so in its own value.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = "sqlite:///./emergency_dashboard.db"
    SECRET_KEY: str = "dev-only-not-a-real-secret-set-SECRET_KEY-before-deploying"
    DEBUG: bool = False


settings = Settings()
