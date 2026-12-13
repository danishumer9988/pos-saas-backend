from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0002_dealcomponent_variant_sku"),
        ("sales", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="saleline",
            name="deal",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to="catalog.deal"),
        ),
    ]
