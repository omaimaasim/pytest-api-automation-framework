"""Logging setup. Every logger under ``apiframework`` follows LOG_LEVEL."""

from __future__ import annotations

import logging

LOGGER_NAME = "apiframework"


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"{LOGGER_NAME}.{name}")


def configure_logging(level: str) -> None:
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level.upper())
