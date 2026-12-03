"""DB 模型。

出题平台的核心实体从 Problem 开始，后续按需补充测试数据、评测记录等表。
新建模型一律继承 ``TimestampMixin``，自动获得 created_at / updated_at。
"""

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from distributary.core.db import Base, TimestampMixin


class Problem(TimestampMixin, Base):
    __tablename__ = "problems"

    id: Mapped[int] = mapped_column(primary_key=True)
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
