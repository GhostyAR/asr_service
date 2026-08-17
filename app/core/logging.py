"""Structured JSON logging configuration using loguru.

This module configures loguru to emit JSON-formatted log records to stdout.
It also installs an intercept handler that bridges the standard ``logging``
module (used throughout the codebase via ``logging.getLogger(__name__)``)
into loguru, so all log output is unified in JSON format.
"""
import sys
import logging

from loguru import logger

try:
    from app.core.config import settings
    _DEBUG = settings.DEBUG
except Exception:
    _DEBUG = False


class InterceptHandler(logging.Handler):
    """Redirect standard-library logging into loguru.

    This allows code that uses ``logging.getLogger(__name__)`` to emit
    through the same loguru sinks, producing unified JSON output.
    """

    def emit(self, record: logging.LogRecord) -> None:
        """Emit a log record through loguru.

        Args:
            record: The standard-library log record to forward.
        """
        level: str | int
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno  # type: ignore

        logger.opt(depth=6, exception=record.exc_info).log(
            level, record.getMessage()
        )


def configure_logging(debug: bool = False) -> None:
    """Configure loguru to emit JSON-formatted logs to stdout.

    Removes any existing loguru sinks, then installs a JSON-serializing sink
    on stdout.  Also installs :class:`InterceptHandler` on the stdlib root
    logger so that ``logging.getLogger(...)`` calls throughout the codebase
    are funneled through loguru.

    Args:
        debug: If True, set log level to DEBUG; otherwise INFO.
    """
    logger.remove()
    logger.add(
        sys.stdout,
        level="DEBUG" if debug else "INFO",
        serialize=True,
        enqueue=False,
        catch=True,
    )

    # Bridge stdlib logging → loguru
    logging.basicConfig(handlers=[InterceptHandler()], level=logging.DEBUG)
    logging.getLogger().handlers = [InterceptHandler()]
