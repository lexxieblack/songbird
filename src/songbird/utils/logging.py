"""Structured logging configuration for Songbird using structlog.

Provides structured, contextual logging with consistent formatting across the application.
Supports both development (console) and production (JSON) output formats.
"""

import logging
import sys
from collections.abc import MutableMapping

import structlog


def _enrich_error(
    logger: object,  # noqa: ARG001
    method_name: str,  # noqa: ARG001
    event_dict: MutableMapping[str, object],
) -> MutableMapping[str, object]:
    error = event_dict.get("error")
    if isinstance(error, BaseException):
        event_dict["error"] = str(error)
        event_dict["error_type"] = type(error).__name__
        if hasattr(error, "status"):
            event_dict["error_status"] = error.status
        if hasattr(error, "code"):
            event_dict["error_code"] = error.code
        if hasattr(error, "text"):
            event_dict["error_text"] = error.text
    return event_dict


def setup_logging(log_level: str = "INFO") -> structlog.BoundLogger:
    """Configure structured logging with structlog.

    Sets up structlog with appropriate processors for structured logging:
    - Merges context variables for request-scoped logging
    - Adds log levels to output
    - ISO-format timestamps
    - Console rendering for development (can be swapped to JSON for production)

    Args:
        log_level: Logging level as string (DEBUG, INFO, WARNING, ERROR, CRITICAL).
            Defaults to "INFO".

    Returns:
        Configured structlog logger instance for the application.

    Example:
        >>> logger = setup_logging("DEBUG")
        >>> logger.info("application_started", version="2.0.0")
    """
    # Convert log level string to logging constant
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)

    # Configure standard library logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=numeric_level,
    )

    # httpx logs every outbound request at INFO, which floods the console with
    # grounding HEADs and link/media fetches. Keep their own loggers quiet.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # Configure structlog processors
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            _enrich_error,
            structlog.dev.ConsoleRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )

    return structlog.get_logger("songbird")  # type: ignore[no-any-return]


def get_logger(name: str) -> structlog.BoundLogger:
    """Get a structlog logger instance with the given name.

    Args:
        name: Logger name, typically the module name or component identifier.

    Returns:
        Configured structlog logger bound to the specified name.

    Example:
        >>> logger = get_logger("songbird.commands")
        >>> logger.info("command_executed", command="ping", user_id=12345)
    """
    return structlog.get_logger(name)  # type: ignore[no-any-return]


# Convenience logger for general application use
logger = get_logger("songbird")
