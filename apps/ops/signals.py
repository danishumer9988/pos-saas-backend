from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver

from apps.accounts.models import Company
from apps.sales.models import Order

from .defaults import empty_settings
from .models import CompanySettings, Table


CLOSED_ORDER_STATUSES = ("completed", "cancelled")


def sync_table_status(company_id, table_id):
    """
    Sync table status from active dine-in orders.

    - Active order with status new/preparing/ready -> occupied
    - All active orders served -> seated
    - No active orders -> free (only if currently occupied/seated)
    """
    if not company_id or not table_id:
        return
    try:
        table = Table.objects.filter(id=table_id, company_id=company_id).first()
        if not table:
            return

        active_qs = Order.objects.filter(
            company_id=company_id,
            table_id=table_id,
            order_type="dine_in",
        ).exclude(status__in=CLOSED_ORDER_STATUSES)

        if active_qs.exists():
            statuses = set(active_qs.values_list("status", flat=True))
            target = "seated" if statuses <= {"served"} else "occupied"
            if table.status != target:
                table.status = target
                table.save(update_fields=["status"])
        else:
            if table.status in ("occupied", "seated"):
                table.status = "free"
                table.save(update_fields=["status"])
    except Exception:
        pass


def _sync_table_status_for_order(order: Order) -> None:
    if getattr(order, "company_id", None) and getattr(order, "table_id", None):
        sync_table_status(order.company_id, order.table_id)


@receiver(post_save, sender=Order)
def sync_table_on_order_save(sender, instance, **kwargs):
    _sync_table_status_for_order(instance)


@receiver(post_delete, sender=Order)
def sync_table_on_order_delete(sender, instance, **kwargs):
    _sync_table_status_for_order(instance)


@receiver(post_save, sender=Company)
def create_settings_for_new_company(sender, instance, created, **kwargs):
    """Guarantee a settings row exists the moment a Company is created."""
    if not created:
        return
    CompanySettings.objects.get_or_create(
        company=instance,
        defaults={"data": empty_settings(instance.name)},
    )