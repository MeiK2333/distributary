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
    # 单个题目的测试数据组数限制，默认 1000 组
    testdata_count_limit: int = 1000
    # 单个测试数据文件的大小限制（字节），默认 64 MiB
    testdata_file_size_limit_bytes: int = 64 * 1024 * 1024

    # 单个题目的附件数量限制，默认 100 个
    attachment_count_limit: int = 100
    # 单个附件的大小限制（字节），默认 64 MiB
    attachment_file_size_limit_bytes: int = 64 * 1024 * 1024

    # Generator 执行：单组时限（毫秒）与内存限额（KiB），与题目限额解耦
    generator_time_limit_ms: int = 10000
    generator_memory_limit_kib: int = 524288
    # 单次提交的组数上限
    generator_run_case_limit: int = 100
    # 一次生成的输入总量上限（字节），默认 256 MiB
    generator_run_total_bytes_limit: int = 256 * 1024 * 1024
    # 生成结果目录的保留期（秒），下次提交时清理过期的
    generator_run_keep_seconds: int = 3600

    # Validator 执行：单个测试点的时限（毫秒）与内存限额（KiB），与题目限额解耦
    validator_time_limit_ms: int = 10000
    validator_memory_limit_kib: int = 524288
    # 校验结果目录的保留期（秒），下次提交时清理过期的；结果只在弹窗里一次性查看
    validator_run_keep_seconds: int = 3600
    # 同步等待一次校验结果的上限（秒），超时返回 504，任务继续执行
    validator_run_timeout_seconds: int = 300

    # 批量执行结果目录的保留期（秒），下次提交时清理过期的
    testexec_run_keep_seconds: int = 3600

    # 日志级别（loguru 输出到 stderr）
    log_level: str = "INFO"

    # FastAPI 服务
    host: str = "127.0.0.1"
    port: int = 8000
    debug: bool = False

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
