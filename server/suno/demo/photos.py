"""Fotos de la demo: PNG pequeños generados en memoria (⚑5 del plan), sin imágenes reales.

Un degradado del color de la obra con una franja que cambia con `seed`: dos fotos distintas tienen
bytes distintos (y por eso `sha256` distintos), y la misma foto da siempre los mismos bytes.
"""

from __future__ import annotations

import struct
import zlib

WIDTH, HEIGHT = 96, 64


def _chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def demo_png(color: tuple[int, int, int], seed: int) -> bytes:
    red, green, blue = color
    band = (seed * 7) % (HEIGHT - 8)
    rows = []
    for y in range(HEIGHT):
        row = bytearray(b"\x00")  # filtro "ninguno"
        for x in range(WIDTH):
            if band <= y < band + 8:
                row += bytes((250, 250, 245))
            else:
                shade = (x + y + seed) % 64
                row += bytes((min(255, red + shade), min(255, green + shade), min(255, blue)))
        rows.append(bytes(row))
    header = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
        + _chunk(b"IEND", b"")
    )
