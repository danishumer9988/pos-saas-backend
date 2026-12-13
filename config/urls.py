
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path


def health(request):
    return JsonResponse({
        "status": "ok",
        "message": "POS API is running"
    })


urlpatterns = [
    path("admin/", admin.site.urls),

    path("api/health/", health),

    path("api/auth/", include("apps.accounts.urls")),
    path("api/", include("apps.ops.urls")),
    path("api/", include("apps.catalog.urls")),
    path("api/", include("apps.parties.urls")),
    path("api/", include("apps.sales.urls")),
    path("api/reports/", include("apps.reports.urls")),
    path("api/platform-admin/", include("apps.platform_admin.urls")),
    path("api/", include("apps.inventory.urls")),
]
