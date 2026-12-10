"""Festivos de Colombia (correspondencia C1, spec 2.1). Puro y sin dependencias.

Ley 51 de 1983 ("Ley Emiliani"): seis fijos, siete que se trasladan al lunes siguiente y cinco
que dependen de la Pascua (Jueves y Viernes Santo en su día; Ascensión, Corpus Christi y Sagrado
Corazón ya caen en lunes con los desplazamientos de la ley: +43, +64 y +71 días). Un festivo
nuevo creado por ley exige cambiar este módulo (limitación conocida).
"""

from __future__ import annotations

from datetime import date, timedelta

__all__ = ["colombian_holidays", "easter_sunday", "next_monday"]

FIXED: tuple[tuple[int, int, str], ...] = (
    (1, 1, "Año Nuevo"),
    (5, 1, "Día del Trabajo"),
    (7, 20, "Día de la Independencia"),
    (8, 7, "Batalla de Boyacá"),
    (12, 8, "Inmaculada Concepción"),
    (12, 25, "Navidad"),
)
MOVED_TO_MONDAY: tuple[tuple[int, int, str], ...] = (
    (1, 6, "Reyes Magos"),
    (3, 19, "San José"),
    (6, 29, "San Pedro y San Pablo"),
    (8, 15, "Asunción de la Virgen"),
    (10, 12, "Día de la Raza"),
    (11, 1, "Todos los Santos"),
    (11, 11, "Independencia de Cartagena"),
)
FROM_EASTER: tuple[tuple[int, str], ...] = (
    (-3, "Jueves Santo"),
    (-2, "Viernes Santo"),
    (43, "Ascensión del Señor"),
    (64, "Corpus Christi"),
    (71, "Sagrado Corazón"),
)


def easter_sunday(year: int) -> date:
    """Domingo de Pascua (algoritmo anónimo gregoriano de Meeus, Jones y Butcher)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    shift = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * shift) // 451
    month, day = divmod(h + shift - 7 * m + 114, 31)
    return date(year, month, day + 1)


def next_monday(day: date) -> date:
    """El mismo día si es lunes; si no, el lunes siguiente."""
    return day + timedelta(days=(7 - day.weekday()) % 7)


def colombian_holidays(year: int) -> dict[date, str]:
    """Los festivos del año, por fecha y en orden. Si dos caen el mismo día (en 2025, Sagrado
    Corazón y San Pedro y San Pablo el 30 de junio) la fecha es una sola y los nombres se unen
    con "; " (⚑D23)."""
    found: dict[date, list[str]] = {}
    for month, day, name in FIXED:
        found.setdefault(date(year, month, day), []).append(name)
    for month, day, name in MOVED_TO_MONDAY:
        found.setdefault(next_monday(date(year, month, day)), []).append(name)
    easter = easter_sunday(year)
    for offset, name in FROM_EASTER:
        found.setdefault(easter + timedelta(days=offset), []).append(name)
    return {day: "; ".join(names) for day, names in sorted(found.items())}
