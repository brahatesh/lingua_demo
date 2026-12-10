"""Small structured logging and duration helpers."""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter


def configure_logging(level: str) -> None:
    """Configure diagnostic logging without affecting learner output."""
    logger = logging.getLogger("lingua")
    logger.handlers.clear()
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False


def log_event(event: str, **fields: object) -> None:
    """Emit one JSON diagnostic event."""
    logging.getLogger("lingua").info(json.dumps({"event": event, **fields}, default=str))


@contextmanager
def measured(component: str, timings: dict[str, list[float]]) -> Iterator[None]:
    """Record measured wall-clock duration for one component invocation."""
    started = perf_counter()
    try:
        yield
    finally:
        duration_ms = (perf_counter() - started) * 1000
        timings.setdefault(component, []).append(round(duration_ms, 3))
        log_event("component_timing", component=component, duration_ms=round(duration_ms, 3))
