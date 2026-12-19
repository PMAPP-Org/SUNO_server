"""Límites de ritmo de Microsoft (correspondencia C3, spec 3.4): `429`, `503` y `Retry-After`."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

__all__ = ["DOWN", "THROTTLED", "TRY_LATER", "retry_after"]

THROTTLED = "throttled"
TRY_LATER = "Microsoft pidió esperar: SUNO volverá a leer la cuenta más tarde."
DOWN = "Microsoft no respondió bien: SUNO lo intentará otra vez."


def retry_after(headers: Mapping[str, str]) -> timedelta | None:
    """Segundos o fecha HTTP (RFC 9110). `None` si falta o no se entiende. Quien la usa aplica
    el tope de una hora."""
    raw = headers.get("retry-after", "").strip()
    if not raw:
        return None
    if raw.isdigit():
        return timedelta(seconds=min(int(raw), 86400))
    try:
        moment = parsedate_to_datetime(raw)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(moment - datetime.now(UTC), timedelta(0))
