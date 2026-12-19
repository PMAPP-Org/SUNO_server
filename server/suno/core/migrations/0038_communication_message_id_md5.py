"""#185: el índice de `Communication.message_id` pasa a ser sobre su MD5, como en `mail_message`.

Un `Message-ID` de hasta 998 caracteres no ASCII que no se comprimen pasa el límite de una fila
de índice btree (2704 bytes) y la inserción fallaba. Es aditiva para la versión anterior (ADR-0025):
sigue buscando por el valor exacto, solo que sin índice durante el despliegue, y la tabla es
pequeña. Al revertir vuelve el índice simple, que falla si ya hay un `Message-ID` así guardado.
"""

import django.db.models.functions.text
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0037_mail_microsoft"),
    ]

    operations = [
        migrations.RemoveIndex(
            model_name="communication",
            name="communication_message_id_idx",
        ),
        migrations.AddIndex(
            model_name="communication",
            index=models.Index(
                models.F("org"),
                django.db.models.functions.text.MD5("message_id"),
                condition=models.Q(("message_id", ""), _negated=True),
                name="communication_msgid_md5_idx",
            ),
        ),
    ]
