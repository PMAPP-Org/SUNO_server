# Demo de portafolio (ADR-0055): marca de la organización que crea `seed_portfolio_demo`.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0044_provision_inventory_access'),
    ]

    operations = [
        migrations.AddField(
            model_name='organization',
            name='is_demo',
            field=models.BooleanField(
                db_default=False,
                default=False,
                editable=False,
                help_text='La marca solo la pone seed_portfolio_demo; sin ella, el comando nunca la borra.',
                verbose_name='organización de demo',
            ),
        ),
    ]
