"""一次性脚本：drop_all + create_all 重建开发库（1.0.0 前不做迁移的约定流程）。"""

from distributary.core.db import Base, engine


def main() -> None:
    from distributary.core import models  # noqa: F401 确保表注册

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    print("recreated")


if __name__ == "__main__":
    main()
