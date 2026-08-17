"""
Tests for structured JSON logging configuration.
Verifies that loguru is configured and stdlib logging is bridged to it.
"""
import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_configure_logging_function_exists():
    """Verify configure_logging function exists and is callable."""
    from app.core.logging import configure_logging
    assert callable(configure_logging)


@pytest.mark.asyncio
async def test_configure_logging_sets_up_handlers():
    """Verify configure_logging installs loguru handlers and intercept handler."""
    from app.core.logging import configure_logging, InterceptHandler
    from loguru import logger
    import logging

    configure_logging(debug=False)

    # loguru should have at least one handler after configure
    assert len(logger._core.handlers) >= 1

    # stdlib logging root should have InterceptHandler
    root_logger = logging.getLogger()
    handler_types = [type(h).__name__ for h in root_logger.handlers]
    assert "InterceptHandler" in handler_types


@pytest.mark.asyncio
async def test_configure_logging_debug_mode():
    """Verify configure_logging sets DEBUG level when debug=True."""
    from app.core.logging import configure_logging
    from loguru import logger

    configure_logging(debug=True)

    # loguru should have at least one handler
    assert len(logger._core.handlers) >= 1
    # The handler level should be DEBUG (levelno 10)
    for h in logger._core.handlers.values():
        assert h.levelno == 10  # DEBUG level in loguru
