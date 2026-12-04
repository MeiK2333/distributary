from collections.abc import Iterator
from datetime import datetime

from sqlalchemy import DateTime, create_engine, event, func
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from distributary.core.config import settings


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    """所有表通用的 created_at / updated_at，新建模型时直接继承。"""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# SQLite 需要允许跨线程（uvicorn 的线程池里会用到）
_connect_args = (
    {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
)

engine = create_engine(settings.database_url, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
    """SQLite 默认 foreign_keys = OFF；开启后 ondelete 级联才生效。"""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


if engine.dialect.name == "sqlite":
    event.listen(engine, "connect", _enable_foreign_keys)


def create_all() -> None:
    # import models 确保表都已注册到 Base.metadata
    from distributary.core import models  # noqa: F401

    Base.metadata.create_all(engine)


def get_db() -> Iterator[Session]:
    """FastAPI 依赖：请求级会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
