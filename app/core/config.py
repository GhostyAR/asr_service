from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    # Database
    POSTGRES_USER: str = Field(..., env="POSTGRES_USER")
    POSTGRES_PASSWORD: str = Field(..., env="POSTGRES_PASSWORD")
    POSTGRES_DB: str = Field(..., env="POSTGRES_DB")
    POSTGRES_HOST: str = Field(..., env="POSTGRES_HOST")
    POSTGRES_PORT: int = Field(5432, env="POSTGRES_PORT")

    # Security
    SECRET_KEY: str = Field(..., env="SECRET_KEY")
    ALGORITHM: str = Field(..., env="ALGORITHM")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(30, env="ACCESS_TOKEN_EXPIRE_MINUTES")

    # ASR Service
    ASR_SERVICE_URL: str = Field(..., env="ASR_SERVICE_URL")
    ASR_TIMEOUT_SECONDS: float = Field(30.0, env="ASR_TIMEOUT_SECONDS")

    # Application
    DEBUG: bool = Field(False, env="DEBUG")

    # Object storage (MinIO, S3-compatible)
    S3_ENDPOINT: str = Field("http://localhost:9000", env="S3_ENDPOINT")
    S3_ACCESS_KEY: str = Field("minioadmin", env="S3_ACCESS_KEY")
    S3_SECRET_KEY: str = Field("minioadmin", env="S3_SECRET_KEY")
    S3_BUCKET: str = Field("asr-audio", env="S3_BUCKET")
    STAGING_DIR: str = Field("./staging", env="STAGING_DIR")

    # Redis (rate limiting + cache; Taskiq arrives in a later milestone)
    REDIS_URL: str = Field("redis://localhost:6379/0", env="REDIS_URL")
    REDIS_PASSWORD: str = Field("", env="REDIS_PASSWORD")
    REDIS_OP_TIMEOUT_MS: int = Field(50, env="REDIS_OP_TIMEOUT_MS")

    # Circuit breaker (M2) — trips on consecutive Redis connection failures
    BREAKER_FAILURE_THRESHOLD: int = Field(3, env="BREAKER_FAILURE_THRESHOLD")
    BREAKER_COOLDOWN_SECONDS: float = Field(15.0, env="BREAKER_COOLDOWN_SECONDS")

    # Rate limiting (M3) — fixed-window tiers; defaults per spec §4.4
    RATE_LIMIT_AUTH_PER_MIN: int = Field(5, env="RATE_LIMIT_AUTH_PER_MIN")
    RATE_LIMIT_HEAVY_PER_MIN: int = Field(10, env="RATE_LIMIT_HEAVY_PER_MIN")
    RATE_LIMIT_READ_PER_MIN: int = Field(120, env="RATE_LIMIT_READ_PER_MIN")
    RATE_LIMIT_WINDOW_SECONDS: int = Field(60, env="RATE_LIMIT_WINDOW_SECONDS")

    # User cache (M5) — cache-aside on the auth dependency's user-by-id lookup
    USER_CACHE_TTL_SECONDS: int = Field(300, env="USER_CACHE_TTL_SECONDS")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()