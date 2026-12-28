# Demo de portafolio (ADR-0055): las fotos del cierre mensual siguen sin poder editarse ni
# borrarse, salvo el DELETE de las filas de la organización que la purga de la demo nombra en
# `suno.purge_org` (`SET LOCAL`, solo dentro de su transacción). Sin la variable, o con otra
# organización, todo sigue prohibido. El reverse devuelve las funciones de 0033 tal cual.

from django.db import migrations

#: Mismo cuerpo que 0033, con la excepción de la purga al principio del DELETE.
SNAPSHOT_WITH_PURGE = """
CREATE OR REPLACE FUNCTION period_snapshot_immutable() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF current_setting('suno.purge_org', true) = OLD.org_id::text THEN
            RETURN OLD;
        END IF;
        RAISE EXCEPTION 'period_snapshot es inmutable: no se borra';
    END IF;
    IF NEW.id <> OLD.id OR NEW.org_id <> OLD.org_id OR NEW.period_id <> OLD.period_id
       OR NEW.version <> OLD.version OR NEW.taken_at <> OLD.taken_at
       OR NEW.taken_by_id <> OLD.taken_by_id OR NEW.calc_version <> OLD.calc_version
       OR NEW.data::text <> OLD.data::text OR NEW.fingerprint <> OLD.fingerprint THEN
        RAISE EXCEPTION 'period_snapshot es inmutable: solo se marca como reemplazada';
    END IF;
    IF OLD.superseded_at IS NOT NULL
       AND (NEW.superseded_at IS DISTINCT FROM OLD.superseded_at
            OR NEW.reopen_reason <> OLD.reopen_reason) THEN
        RAISE EXCEPTION 'period_snapshot ya está reemplazada';
    END IF;
    IF NEW.superseded_at IS NOT NULL AND NEW.reopen_reason = '' THEN
        RAISE EXCEPTION 'period_snapshot reemplazada sin motivo';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

BUDGET_VERSION_WITH_PURGE = """
CREATE OR REPLACE FUNCTION period_snapshot_budget_version_immutable() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND current_setting('suno.purge_org', true) = OLD.org_id::text THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'period_snapshot_budget_version es inmutable';
END;
$$ LANGUAGE plpgsql;
"""

#: Las funciones de 0033, sin cambios (el reverse).
SNAPSHOT_ORIGINAL = """
CREATE OR REPLACE FUNCTION period_snapshot_immutable() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'period_snapshot es inmutable: no se borra';
    END IF;
    IF NEW.id <> OLD.id OR NEW.org_id <> OLD.org_id OR NEW.period_id <> OLD.period_id
       OR NEW.version <> OLD.version OR NEW.taken_at <> OLD.taken_at
       OR NEW.taken_by_id <> OLD.taken_by_id OR NEW.calc_version <> OLD.calc_version
       OR NEW.data::text <> OLD.data::text OR NEW.fingerprint <> OLD.fingerprint THEN
        RAISE EXCEPTION 'period_snapshot es inmutable: solo se marca como reemplazada';
    END IF;
    IF OLD.superseded_at IS NOT NULL
       AND (NEW.superseded_at IS DISTINCT FROM OLD.superseded_at
            OR NEW.reopen_reason <> OLD.reopen_reason) THEN
        RAISE EXCEPTION 'period_snapshot ya está reemplazada';
    END IF;
    IF NEW.superseded_at IS NOT NULL AND NEW.reopen_reason = '' THEN
        RAISE EXCEPTION 'period_snapshot reemplazada sin motivo';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

BUDGET_VERSION_ORIGINAL = """
CREATE OR REPLACE FUNCTION period_snapshot_budget_version_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'period_snapshot_budget_version es inmutable';
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0045_organization_is_demo'),
    ]

    operations = [
        migrations.RunSQL(sql=SNAPSHOT_WITH_PURGE, reverse_sql=SNAPSHOT_ORIGINAL),
        migrations.RunSQL(sql=BUDGET_VERSION_WITH_PURGE, reverse_sql=BUDGET_VERSION_ORIGINAL),
    ]
