from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0006_deal_dealcomponent"),
    ]

    operations = [
        migrations.AddField(
            model_name="dealcomponent",
            name="variant_sku",
            field=models.CharField(blank=True, max_length=64),
        ),
    ]
