import inspect
import logging
import sys

import loguru


class InterceptHandler(logging.Handler):
    """把标准库 logging 的记录转发给 loguru。

    uvicorn / celery / sqlalchemy 等第三方库仍走 stdlib logging，挂上这个
    handler 后它们的日志统一由 loguru 输出；记录继续向上传播，pytest 的
    caplog 不受影响。
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level: str | int = record.levelname
        except ValueError:
            level = record.levelno
        # loguru 官方配方：从 emit 起回溯，跳过 stdlib logging 的内部栈帧
        frame, depth = inspect.currentframe(), 0
        while frame and (depth == 0 or frame.f_code.co_filename == logging.__file__):
            frame = frame.f_back
            depth += 1
        loguru.logger.opt(depth=depth, exception=record.exc_info).log(
            level, record.getMessage()
        )


def setup_logging(level: str = "INFO") -> None:
    """初始化全局日志：loguru 输出到 stderr，第三方库日志经 InterceptHandler 汇入。"""
    loguru.logger.remove()
    loguru.logger.add(
        sys.stderr,
        level=level.upper(),
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
            "<level>{message}</level>"
        ),
    )
    logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error", "celery"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
