from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    SettingsView,
    TableViewSet,
    FloorViewSet,
    NotificationViewSet,
    PurchaseViewSet,
    ExpenseViewSet,
    RegisterViewSet,
)
from .reservation_views import ReservationViewSet, WaitingListViewSet
from .dine_in_views import DineInOverviewView, TableStatusView, MoveOrderTableView
from .counter_views import (
    ShopLocationViewSet,
    POSCounterViewSet,
    CashierAssignmentViewSet,
    ResolvePOSDeviceView,
    SelectPOSCounterView,
)
from .attendance_views import StaffAttendanceViewSet

router = DefaultRouter()
router.register("floors", FloorViewSet, basename="floors")
router.register("tables", TableViewSet, basename="tables")
router.register("notifications", NotificationViewSet, basename="notifications")
router.register("purchases", PurchaseViewSet, basename="purchases")
router.register("expenses", ExpenseViewSet, basename="expenses")
router.register("registers", RegisterViewSet, basename="registers")
router.register("shop-locations", ShopLocationViewSet, basename="shop-locations")
router.register("pos-counters", POSCounterViewSet, basename="pos-counters")
router.register("cashier-assignments", CashierAssignmentViewSet, basename="cashier-assignments")
router.register("reservations", ReservationViewSet, basename="reservations")
router.register("waitlist", WaitingListViewSet, basename="waitlist")
router.register("attendance", StaffAttendanceViewSet, basename="staff-attendance")

urlpatterns = [
    path("settings/", SettingsView.as_view()),
    path("pos-device/resolve/", ResolvePOSDeviceView.as_view()),
    path("pos-counter/select/", SelectPOSCounterView.as_view()),
    path("dine-in/", DineInOverviewView.as_view()),
    path("dine-in/tables/<uuid:table_id>/status/", TableStatusView.as_view()),
    path("dine-in/orders/<uuid:order_id>/move-table/", MoveOrderTableView.as_view()),
] + router.urls