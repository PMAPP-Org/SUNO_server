"""Borrar la organización de demo entera (⚑3 y ⚑4 del plan, ADR-0055).

Solo una organización con `is_demo=True` y el nombre pedido. Se borra por introspección: cada tabla
con `org_id`, las tablas m2m de sus usuarios, `app_user` y `organization`, con `DELETE` crudo y en
una sola transacción. En PostgreSQL las FK de Django son `DEFERRABLE INITIALLY DEFERRED`: el orden
no importa y la integridad se comprueba al final. Si algo **fuera** de la demo apunta a una fila
borrada, falla y no se borra nada.

Las fotos del cierre mensual son inmutables (disparadores de 0033): la migración 0046 solo deja
borrar las filas de la organización que la transacción nombra en `suno.purge_org` (`SET LOCAL`).
Sin DDL: no se bloquea ninguna tabla compartida. También se borran los intentos de acceso (axes) y
las ventanas de rate limiting de sus usuarios, y los blobs que solo usaba la demo (de `blob` y,
tras confirmar, del almacén), salvo los recientes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID

from axes.models import AccessAttempt, AccessFailureLog, AccessLog
from django.apps import apps
from django.conf import settings
from django.db import OperationalError, connection, models, transaction
from django.utils import timezone

from suno.attachments.storage import get_blob_store
from suno.core import ratelimit
from suno.core.models import AppUser, Blob, Organization, RateLimitBucket

__all__ = ["DemoBusy", "DemoRefused", "PurgeResult", "find_demo", "org_tables", "purge"]

logger = logging.getLogger(__name__)

#: Cuánto espera un bloqueo antes de rendirse (una fila de la demo en uso por otra sesión).
LOCK_TIMEOUT = "5s"
#: Código de PostgreSQL de `lock_timeout` (lock_not_available).
LOCK_NOT_AVAILABLE = "55P03"


class DemoRefused(Exception):
    """La organización no es la demo (sin marca, otro nombre) o no se puede tocar."""


class DemoBusy(Exception):
    """Otra sesión tiene bloqueada alguna fila de la demo: no se borró nada; reintentar."""


@dataclass
class PurgeResult:
    rows: int = 0
    tables: int = 0
    users: int = 0
    blobs: list[str] = field(default_factory=list)
    #: Blobs huérfanos que no se borran por recientes (los podría estar reusando una subida).
    recent: int = 0
    #: Archivos que el almacén no pudo borrar (se informa; el borrado en la BD ya quedó).
    store_failures: int = 0


def find_demo(name: str) -> Organization | None:
    """La organización de demo con ese nombre exacto, o `None`. Nunca una sin marca."""
    return Organization.objects.filter(name=name, is_demo=True).order_by("created_at").first()


def _org_field(model: type[models.Model]) -> models.Field[Any, Any] | None:
    for item in model._meta.concrete_fields:
        if item.is_relation and item.related_model is Organization:
            return item
    return None


def org_tables() -> list[tuple[type[models.Model], str]]:
    """Cada modelo con una FK a la organización (salvo `AppUser`) y el nombre de su columna."""
    found = []
    for model in apps.get_models(include_auto_created=True):
        if model is AppUser or model._meta.proxy or not model._meta.managed:
            continue
        org = _org_field(model)
        if org is not None:
            found.append((model, org.column))
    return found


def _user_link_tables() -> list[tuple[type[models.Model], str]]:
    """Tablas m2m automáticas de `AppUser` (grupos y permisos): no tienen `org_id`."""
    found = []
    for model in apps.get_models(include_auto_created=True):
        if not model._meta.auto_created or _org_field(model) is not None:
            continue
        for item in model._meta.concrete_fields:
            if item.is_relation and item.related_model is AppUser:
                found.append((model, item.column))
    return found


def _blob_references() -> list[tuple[type[models.Model], str]]:
    """Columnas que guardan un `sha256` de `blob`: las FK y los campos `sha256` sueltos."""
    found = []
    for model in apps.get_models(include_auto_created=True):
        if model is Blob:
            continue
        for item in model._meta.concrete_fields:
            if (item.is_relation and item.related_model is Blob) or (
                item.name == "sha256" and isinstance(item, models.CharField)
            ):
                found.append((model, item.column))
    return found


def _demo_blobs(org_id: UUID) -> set[str]:
    shas: set[str] = set()
    for model, column in _blob_references():
        org = _org_field(model)
        if org is None:
            continue
        table = connection.ops.quote_name(model._meta.db_table)
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT DISTINCT {connection.ops.quote_name(column)} FROM {table} "  # nosec B608
                f"WHERE {connection.ops.quote_name(org.column)} = %s",
                [org_id],
            )
            shas.update(row[0] for row in cursor.fetchall() if row[0])
    return shas


def _still_used(shas: set[str]) -> set[str]:
    used: set[str] = set()
    if not shas:
        return used
    for model, column in _blob_references():
        table = connection.ops.quote_name(model._meta.db_table)
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT DISTINCT {connection.ops.quote_name(column)} FROM {table} "  # nosec B608
                f"WHERE {connection.ops.quote_name(column)} = ANY(%s)",
                [list(shas)],
            )
            used.update(row[0] for row in cursor.fetchall())
    return used


def _delete(table: str, column: str, values: list[Any]) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            f"DELETE FROM {connection.ops.quote_name(table)} "  # nosec B608
            f"WHERE {connection.ops.quote_name(column)} = ANY(%s)",
            [values],
        )
        return int(cursor.rowcount)


def _execute(sql: str, params: list[Any] | None = None) -> None:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)


def _blob_margin() -> timedelta:
    """El mismo margen que el GC de adjuntos: un blob más nuevo puede estar en plena subida."""
    return timedelta(hours=int(settings.ATTACHMENT_UNCONFIRMED_MAX_AGE_HOURS))


def purge(org: Organization, *, name: str) -> PurgeResult:
    """Borra la organización de demo `org` entera. Se niega si no lleva la marca o si el nombre no
    coincide (las dos cosas se vuelven a leer bajo bloqueo). `DemoBusy` si un bloqueo no llega
    en `LOCK_TIMEOUT`: no se borró nada."""
    try:
        return _purge(org, name=name)
    except OperationalError as exc:
        if getattr(exc.__cause__, "sqlstate", None) == LOCK_NOT_AVAILABLE:
            raise DemoBusy(
                "Otra sesión está usando filas de la demo y no se liberaron a tiempo; no se borró "
                "nada. Reintenta en unos minutos."
            ) from exc
        raise


def _purge(org: Organization, *, name: str) -> PurgeResult:
    result = PurgeResult()
    with transaction.atomic():
        # Todo `SET LOCAL`: vale hasta el fin de la transacción exterior (si esta va anidada, la
        # de quien llama) y nunca sale de ella.
        _execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
        locked = Organization.objects.select_for_update().filter(pk=org.pk).first()
        if locked is None or not locked.is_demo or locked.name != name:
            raise DemoRefused(
                f"«{name}» no es una organización de demo creada por seed_portfolio_demo."
            )
        # Los disparadores de las fotos del cierre (0046) solo dejan borrar las de esta org.
        _execute("SELECT set_config('suno.purge_org', %s, true)", [str(locked.pk)])
        users = list(AppUser.objects.filter(org=locked).values_list("pk", "username"))
        shas = _demo_blobs(locked.pk)
        # Las FK de Django ya son diferidas; esto también difiere las que alguien hubiera puesto
        # inmediatas antes en la misma transacción. Al anidar, el modo que se deja al final
        # (`DEFERRED`, el de siempre) es también el de la transacción de quien llama.
        _execute("SET CONSTRAINTS ALL DEFERRED")
        for model, column in org_tables():
            deleted = _delete(model._meta.db_table, column, [locked.pk])
            result.rows += deleted
            result.tables += 1 if deleted else 0
        if users:
            ids = [pk for pk, _ in users]
            names = [username for _, username in users]
            for model, column in _user_link_tables():
                result.rows += _delete(model._meta.db_table, column, ids)
            for log in (AccessAttempt, AccessLog, AccessFailureLog):
                result.rows += log.objects.filter(username__in=names).delete()[0]
            keys = [key for pk in ids for key in ratelimit.user_keys(str(pk))]
            result.rows += RateLimitBucket.objects.filter(key__in=keys).delete()[0]
            result.users = _delete(AppUser._meta.db_table, "org_id", [locked.pk])
        result.rows += _delete(Organization._meta.db_table, "id", [locked.pk]) + result.users
        # Solo filas de `blob` (un `sha256` suelto puede ser de una capa o un correo), bloqueadas
        # antes de mirar si alguien más las usa, y sin las recientes.
        candidates = set(
            Blob.objects.select_for_update().filter(pk__in=shas).values_list("sha256", flat=True)
        )
        unused = candidates - _still_used(candidates)
        threshold = timezone.now() - _blob_margin()
        orphans = sorted(
            Blob.objects.filter(pk__in=unused, created_at__lte=threshold).values_list(
                "sha256", flat=True
            )
        )
        result.recent = len(unused) - len(orphans)
        if orphans:
            _delete(Blob._meta.db_table, "sha256", orphans)
        # Las FK diferidas se comprueban aquí: si algo de fuera apuntaba a la demo, falla y la
        # transacción entera se revierte. Luego se vuelve al modo de siempre (ver arriba).
        _execute("SET CONSTRAINTS ALL IMMEDIATE")
        _execute("SET CONSTRAINTS ALL DEFERRED")
        result.blobs = orphans
        logger.warning(
            "Demo de portafolio borrada: org=%s filas=%s usuarios=%s blobs=%s recientes=%s",
            locked.pk, result.rows, result.users, len(orphans), result.recent,
        )  # fmt: skip

        def drop_bytes() -> None:
            try:
                store = get_blob_store()
            except Exception:  # sin almacén no se borra nada, pero la BD ya quedó limpia
                result.store_failures = len(orphans)
                logger.warning("No se pudo abrir el almacén para borrar los blobs de la demo")
                return
            for sha in orphans:
                try:
                    store.delete(sha)
                except Exception:  # un archivo que no se borra no detiene nada
                    result.store_failures += 1
                    logger.warning("No se pudo borrar del almacén el blob %s de la demo", sha)

        transaction.on_commit(drop_bytes)
    return result
