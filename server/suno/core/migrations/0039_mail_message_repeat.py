"""#182: otro correo con un `Message-ID` ya recibido se guarda en la bandeja, con su número.

La unicidad pasa de (organización, `Message-ID`) a (organización, `Message-ID`, número). Durante el
despliegue la versión anterior sigue funcionando: inserta siempre el 0 (`db_default`), que choca
igual que antes, y salta los repetidos.
"""

import django.db.models.functions.text
from django.db import migrations, models


def forget_repeated_ids(apps, schema_editor):
    """Al revertir, los repetidos no caben en la unicidad de antes. No se borra ninguno (pueden
    estar radicados): pierden el `Message-ID` en `mail_message` (sigue en el `.eml` y, si se
    radicaron, en `communication`). Al volver a aplicar quedan así: si llega otra copia suya a
    otra cuenta, entra de nuevo a la bandeja."""
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "UPDATE mail_message SET message_id = '', repeat_number = 0 WHERE repeat_number > 0"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0038_communication_message_id_md5"),
    ]

    operations = [
        migrations.AddField(
            model_name="mailmessage",
            name="repeat_number",
            field=models.PositiveIntegerField(db_default=0, default=0, editable=False),
        ),
        migrations.RemoveConstraint(
            model_name="mailmessage",
            name="mail_message_message_id_uq",
        ),
        migrations.AddConstraint(
            model_name="mailmessage",
            constraint=models.UniqueConstraint(
                models.F("org"),
                django.db.models.functions.text.MD5("message_id"),
                models.F("repeat_number"),
                condition=models.Q(("message_id", ""), _negated=True),
                name="mail_message_id_repeat_uq",
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, forget_repeated_ids),
    ]
