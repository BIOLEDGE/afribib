from functools import lru_cache
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_name: str = "AfriBib API"
    database_url: str = "postgresql+psycopg://afribib:afribib@localhost:5432/afribib"
    opensearch_url: str = "http://localhost:9200"
    opensearch_index: str = "afribib-articles"
    opensearch_user: str = "admin"
    opensearch_password: str = "admin"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24
    storage_endpoint: str = "http://localhost:9000"
    storage_access_key: str = ""
    storage_secret_key: str = ""
    cors_origins: list[str] = ["http://localhost:3000"]

    class Config:
        env_file = ".env"


@lru_cache
def get_settings() -> Settings:
    return Settings()
