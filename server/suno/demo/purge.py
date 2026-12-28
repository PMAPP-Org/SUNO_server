"""Borrar la organización de demo entera (⚑3 y ⚑4 del plan, ADR-0055).

Solo una organización con `is_demo=True` y el nombre pedido. Se borra por introspección: cada tabla
con `org_id`, las tablas m2m de sus usuarios, `app_user` y `organization`, con `DELETE` crudo y en
una sola transacción. En PostgreSQL las FK de Django son `DEFERRABLE INITIALLY DEFERRED`: el orden
no importa y la integridad se comprueba al confirmar. Si algo **fuera** de la demo apunta a una fila
borrada, el `COMMIT` falla y no se borra nada.

Los dos disparadores que hacen inmutable la foto del cierre mensual se apagan y se vuelven a
encender dentro de la misma transacción (`ALTER TABLE` bloquea la tabla hasta el commit: nadie más
los ve apagados). Los blobs que solo usaba la demo se borran de `blob` y, tras confirmar, del
almacén configurado.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from django.apps import apps
from django.db import connection, models, transaction

from suno.attachments.storage import get_blob_store
from suno.core.models import AppUser, Blob, Organization

__all__ = ["DemoRefused", "PurgeResult", "find_demo", "org_tables", "purge"]

#: (tabla, disparador) de inmutabilidad que impiden borrar las fotos del cierre (0033_closing).
IMMUTABLE_TRIGGERS = (
    ("period_snapshot", "period_snapshot_immutable"),
    ("period_snapshot_budget_version", "period_snapshot_budget_version_immutable"),
)


class DemoRefused(Exception):
    """La organización no es la demo (sin marca, otro nombre) o no se puede tocar."""


@dataclass
class PurgeResult:
    rows: int = 0
    tables: int = 0
    users: int = 0
    blobs: list[str] = field(default_factory=list)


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


def _triggers(action: str) -> None:
    with connection.cursor() as cursor:
        for table, trigger in IMMUTABLE_TRIGGERS:
            cursor.execute(
                f"ALTER TABLE {connection.ops.quote_name(table)} {action} TRIGGER "
                f"{connection.ops.quote_name(trigger)}"
            )


def purge(org: Organization, *, name: str) -> PurgeResult:
    """Borra la organización de demo `org` entera. Se niega si no lleva la marca o si el nombre no
    coincide (las dos cosas se vuelven a leer bajo bloqueo)."""
    result = PurgeResult()
    with transaction.atomic():
        locked = Organization.objects.select_for_update().filter(pk=org.pk).first()
        if locked is None or not locked.is_demo or locked.name != name:
            raise DemoRefused(
                f"«{name}» no es una organización de demo creada por seed_portfolio_demo."
            )
        users = list(AppUser.objects.filter(org=locked).values_list("pk", flat=True))
        shas = _demo_blobs(locked.pk)
        # `ALTER TABLE` no admite comprobaciones de FK pendientes en la tabla: se disparan antes
        # (inmediatas) y se vuelven a diferir para borrar en cualquier orden.
        _constraints("IMMEDIATE")
        _triggers("DISABLE")
        _constraints("DEFERRED")
        for model, column in org_tables():
            deleted = _delete(model._meta.db_table, column, [locked.pk])
            result.rows += deleted
            result.tables += 1 if deleted else 0
        if users:
            for model, column in _user_link_tables():
                result.rows += _delete(model._meta.db_table, column, users)
            result.users = _delete(AppUser._meta.db_table, "org_id", [locked.pk])
        result.rows += _delete(Organization._meta.db_table, "id", [locked.pk]) + result.users
        # Solo los que son filas de `blob` (un `sha256` suelto puede ser de una capa o un correo).
        unused = shas - _still_used(shas)
        orphans = sorted(Blob.objects.filter(pk__in=unused).values_list("sha256", flat=True))
        if orphans:
            _delete(Blob._meta.db_table, "sha256", orphans)
        # Las FK diferidas se comprueban aquí: si algo de fuera apuntaba a la demo, falla y la
        # transacción entera se revierte.
        _constraints("IMMEDIATE")
        _triggers("ENABLE")
        _constraints("DEFERRED")
        result.blobs = orphans

        def drop_bytes() -> None:
            store = get_blob_store()
            for sha in orphans:
                store.delete(sha)

        transaction.on_commit(drop_bytes)
    return result


def _constraints(mode: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(f"SET CONSTRAINTS ALL {mode}")
