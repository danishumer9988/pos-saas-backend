from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from apps.core.stubs import stub_urlpatterns


def health(_request):
    return JsonResponse({"status": "ok"})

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

urlpatterns += stub_urlpatterns