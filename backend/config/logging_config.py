"""
Logging configuration.

Configures structured (JSON) or human-readable logging for the whole
application from a single place. Called once at startup from `main.py`.
"""

import logging
import sys
from logging.config import dictConfig

from backend.config.settings import LogFormat, Settings
from backend.utils.context import get_request_id, get_user_id


class RequestContextFilter(logging.Filter):
    """Injects request-scoped fields (request_id, user_id) into log records.

    Values are populated by `backend.middleware.request_context` via
    `ContextVar`s and default to "-" outside a request lifecycle.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id()
        record.user_id = get_user_id()
        return True


def build_logging_config(settings: Settings) -> dict:
    json_formatter = {
        "()": "pythonjsonlogger.jsonlogger.JsonFormatter",
        "format": "%(asctime)s %(levelname)s %(name)s %(request_id)s %(user_id)s %(message)s",
    }
    text_formatter = {
        "format": "%(asctime)s | %(levelname)-8s | %(name)s | req=%(request_id)s | %(message)s",
    }

    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "request_context": {"()": RequestContextFilter},
        },
        "formatters": {
            "json": json_formatter,
            "text": text_formatter,
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "stream": sys.stdout,
                "formatter": "json" if settings.log_format == LogFormat.JSON else "text",
                "filters": ["request_context"],
            },
        },
        "root": {
            "level": settings.log_level,
            "handlers": ["console"],
        },
        "loggers": {
            "uvicorn": {"level": settings.log_level, "handlers": ["console"], "propagate": False},
            "uvicorn.access": {"level": settings.log_level, "handlers": ["console"], "propagate": False},
            "eagg": {"level": settings.log_level, "handlers": ["console"], "propagate": False},
        },
    }


def configure_logging(settings: Settings) -> None:
    dictConfig(build_logging_config(settings))


def get_logger(name: str) -> logging.Logger:
    """Standard entrypoint for module-level loggers: `logger = get_logger(__name__)`."""
    return logging.getLogger(f"eagg.{name}")
