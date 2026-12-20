from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import (
    LoginView,
    LogoutView,
    MeView,
    PasswordResetRequestView,
    PasswordResetView,
    RefreshView,
    RolePermissionsView,
    SignupView,
    TwoFactorView,
    UserViewSet,
    VerifySectionView,
)

router = DefaultRouter()
router.register("users", UserViewSet, basename="users")

urlpatterns = [
    path("signup/", SignupView.as_view()),
    path("login/", LoginView.as_view()),
    path("refresh/", RefreshView.as_view()),
    path("logout/", LogoutView.as_view()),
    path("me/", MeView.as_view()),
    path("forgot-password/", PasswordResetRequestView.as_view()),
    path("reset-password/", PasswordResetView.as_view()),
    path("two-factor/", TwoFactorView.as_view()),
    path("verify-section/", VerifySectionView.as_view()),
    path("role-permissions/", RolePermissionsView.as_view()),
] + router.urls