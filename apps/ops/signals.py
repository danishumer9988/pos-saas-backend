from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.accounts.models import Company

from .defaults import empty_settings
from .models import CompanySettings


@receiver(post_save, sender=Company)
def create_settings_for_new_company(sender, instance, created, **kwargs):
    """Guarantee a settings row exists the moment a Company is created."""
    if not created:
        return
    CompanySettings.objects.get_or_create(
        company=instance,
        defaults={"data": empty_settings(instance.name)},
    )