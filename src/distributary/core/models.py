from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from distributary.core.db import Base, TimestampMixin


class Problem(TimestampMixin, Base):
    __tablename__ = "problems"
    __table_args__ = (UniqueConstraint("user_id", "display_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    display_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    # 单位：毫秒 / KiB
    time_limit: Mapped[int] = mapped_column(default=1000)
    memory_limit: Mapped[int] = mapped_column(default=65536)
    input_description: Mapped[str] = mapped_column(Text, default="")
    output_description: Mapped[str] = mapped_column(Text, default="")
    hint: Mapped[str] = mapped_column(Text, default="")
    # html / markdown / plain / latex
    format: Mapped[str] = mapped_column(String(16), default="markdown")
    # standard / special（special judge）
    mode: Mapped[str] = mapped_column(String(16), default="standard")
    # acm / oi
    style: Mapped[str] = mapped_column(String(16), default="acm")


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(128))
