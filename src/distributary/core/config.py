"""api / worker 共享配置。

统一使用 ``DISTRIBUTUTARY_`` 前缀的环境变量，可从项目根目录的 ``.env`` 读取；
worker（celery）侧后续迁移到该配置时保持同名变量。
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DISTRIBUTUTARY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 数据库：默认本地 SQLite 文件，生产可换成 postgres 的 URL
    database_url: str = "sqlite:///./db.sqlite3"

    # FastAPI 服务
    host: str = "127.0.0.1"
    port: int = 8000
    debug: bool = False

    # Celery（与 worker/app.py 的默认值保持一致）
    broker_url: str = "redis://127.0.0.1:6379/0"
    result_backend: str = "redis://127.0.0.1:6379/1"


settings = Settings()
