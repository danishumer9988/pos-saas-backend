import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def close_duplicate_open_counter_sessions(apps, schema_editor):
    from django.utils import timezone
    Session = apps.get_model("ops", "RegisterSession")
    seen = set()
    rows = Session.objects.filter(status="open", counter__isnull=False).order_by("company_id", "counter_id", "opened_at")
    for session in rows.iterator():
        key = (session.company_id, session.counter_id)
        if key in seen:
            session.status = "closed"
            session.closed_at = timezone.now()
            session.note = (session.note + "\\nAutomatically closed during migration because this counter had more than one open session.").strip()
            session.save(update_fields=["status", "closed_at", "note"])
        else:
            seen.add(key)


class Migration(migrations.Migration):
    dependencies = [
        ("ops", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="registersession",
            name="cash_in",
            field=models.BigIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="registersession",
            name="cash_out",
            field=models.BigIntegerField(default=0),
        ),
        migrations.RunPython(close_duplicate_open_counter_sessions, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="registersession",
            constraint=models.UniqueConstraint(
                condition=models.Q(("counter__isnull", False), ("status", "open")),
                fields=("company", "counter"),
                name="uniq_open_register_per_counter",
            ),
        ),
        migrations.CreateModel(
            name="RegisterCashMovement",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("direction", models.CharField(choices=[("in", "Cash in"), ("out", "Cash out")], max_length=8)),
                ("amount", models.BigIntegerField()),
                ("reason", models.CharField(max_length=200)),
                ("note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="register_cash_movements", to="accounts.company")),
                ("created_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="register_cash_movements", to=settings.AUTH_USER_MODEL)),
                ("session", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="cash_movements", to="ops.registersession")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="RegisterHandover",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="register_handovers", to="accounts.company")),
                ("from_cashier", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="register_handovers_from", to=settings.AUTH_USER_MODEL)),
                ("session", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="handovers", to="ops.registersession")),
                ("to_cashier", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="register_handovers_to", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]
