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

    # 测试数据存储目录，默认在用户本地数据目录下
    testdata_dir: str = "~/.local/share/distributary/testdata"

    # FastAPI 服务
    host: str = "127.0.0.1"
    port: int = 8000
    debug: bool = False

    # Generator 执行限额：与题目时限解耦，造大数据可能比标程慢
    generator_time_limit_ms: int = 10_000
    generator_memory_limit_kib: int = 512 * 1024

    # Celery（与 worker/app.py 的默认值保持一致）
    broker_url: str = "redis://127.0.0.1:6379/0"
    result_backend: str = "redis://127.0.0.1:6379/1"

    # 代码资源入库前的构建门禁：同步等待 distributary.build.check 结果的上限（秒），
    # 要大于构建 wall（60 s）并留出排队余量
    build_check_timeout_seconds: int = 90

    # JWT 认证：secret 生产环境必须覆盖，过期时间单位为小时
    jwt_secret: str = "dev-secret-change-me-with-a-long-random-value"
    jwt_expire_hours: int = 24


settings = Settings()
