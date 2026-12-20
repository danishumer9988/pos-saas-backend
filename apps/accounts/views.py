from __future__ import annotations

from django.conf import settings
from .permissions import HasModulePermission, permissions_for
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from .models import ROLE_CHOICES, User
from .permissions import HasModulePermission
from .serializers import (
    LoginSerializer,
    PasswordResetRequestSerializer,
    PasswordResetSerializer,
    SignupSerializer,
    UserPublicSerializer,
)
from .tokens import (
    blacklist_refresh,
    clear_refresh_cookie,
    is_refresh_blacklisted,
    issue_tokens,
)


def _cookie_request_origin_allowed(request):
    origin = request.headers.get("Origin")
    if not origin:
        return True
    return origin in getattr(settings, "CORS_ALLOWED_ORIGINS", [])


def _invalid_refresh_response(detail: str = "Invalid token.") -> Response:
    response = Response({"detail": detail}, status=status.HTTP_401_UNAUTHORIZED)
    return clear_refresh_cookie(response)


class IsOwnerOrAdmin(BasePermission):
    message = "Only the company owner or an admin can manage employees and settings."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in ("owner", "admin")
        )


class UserViewSet(viewsets.ModelViewSet):
    permission_module = "employees"
    permission_classes = [IsAuthenticated]
    serializer_class = UserPublicSerializer

    def get_permissions(self):
        if self.request.method not in ("GET", "HEAD", "OPTIONS"):
            return [IsOwnerOrAdmin()]
        return [IsAuthenticated(), HasModulePermission()]

    pagination_class = None

    def get_queryset(self):
        qs = User.objects.filter(company=self.request.user.company).order_by("full_name")
        search = self.request.query_params.get("search")
        role = self.request.query_params.get("role")
        state = self.request.query_params.get("status")
        if search:
            from django.db.models import Q

            qs = qs.filter(Q(full_name__icontains=search) | Q(email__icontains=search))
        if role and role != "all":
            normalized = role.strip().lower().replace(" ", "_")
            if normalized == "super_admin":
                normalized = "owner"
            qs = qs.filter(role=normalized)
        if state == "active":
            qs = qs.filter(is_active=True)
        elif state == "inactive":
            qs = qs.filter(is_active=False)
        return qs

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)


class SignupView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return issue_tokens(user, remember=True)


class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        user.last_active_at = timezone.now()
        user.save(update_fields=["last_active_at"])
        return issue_tokens(user, remember=serializer.validated_data.get("remember", False))


class RefreshView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        if not _cookie_request_origin_allowed(request):
            return Response(
                {"detail": "Untrusted request origin."},
                status=status.HTTP_403_FORBIDDEN,
            )

        token = request.COOKIES.get(settings.REFRESH_COOKIE_NAME)
        if not token:
            return _invalid_refresh_response("Missing token.")

        try:
            refresh = RefreshToken(token)
        except TokenError:
            return _invalid_refresh_response()

        if is_refresh_blacklisted(refresh):
            return _invalid_refresh_response()

        try:
            user = User.objects.get(id=refresh["user_id"])
        except (User.DoesNotExist, KeyError):
            return _invalid_refresh_response()

        if not user.is_active:
            return _invalid_refresh_response("This account has been deactivated.")

        remember = bool(refresh.get("remember", False))

        user.last_active_at = timezone.now()
        user.save(update_fields=["last_active_at"])

        return issue_tokens(user, remember=remember)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserPublicSerializer(request.user).data)


class LogoutView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        if not _cookie_request_origin_allowed(request):
            return Response(
                {"detail": "Untrusted request origin."},
                status=status.HTTP_403_FORBIDDEN,
            )

        raw = request.COOKIES.get(settings.REFRESH_COOKIE_NAME)
        if raw:
            try:
                blacklist_refresh(RefreshToken(raw))
            except TokenError:
                pass

        response = Response(status=status.HTTP_204_NO_CONTENT)
        clear_refresh_cookie(response)
        return response


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        return Response(
            {
                "detail": "Password reset email delivery is not configured. "
                "Contact your administrator."
            },
            status=status.HTTP_501_NOT_IMPLEMENTED,
        )


class PasswordResetView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        return Response(
            {"detail": "Password reset tokens are not configured."},
            status=status.HTTP_501_NOT_IMPLEMENTED,
        )


class TwoFactorView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        return Response(
            {"detail": "Two-factor authentication is not enabled for this account."},
            status=status.HTTP_501_NOT_IMPLEMENTED,
        )


class VerifySectionView(APIView):
    """Verify a user's password + role before unlocking a sidebar section."""
    permission_classes = [IsAuthenticated]

    ALLOWED_SECTIONS = ("live-pos", "admin")

    def post(self, request):
        section = request.data.get("section")
        password = request.data.get("password")

        if section not in self.ALLOWED_SECTIONS:
            return Response(
                {"detail": "Invalid section identifier."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not password or not isinstance(password, str):
            return Response(
                {"detail": "Password is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = request.user
        if not user.is_active:
            return Response(
                {"detail": "This account has been deactivated."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not user.check_password(password):
            return Response(
                {"detail": "Incorrect password."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if section == "live-pos":
            pos_perms = permissions_for(user.role).get("pos", [])
            if "view" not in pos_perms:
                return Response(
                    {"detail": "You do not have permission to access the Live POS section."},
                    status=status.HTTP_403_FORBIDDEN,
                )
        elif section == "admin":
            if user.role not in ("owner", "admin"):
                return Response(
                    {"detail": "You do not have permission to access the Admin section."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        try:
            from apps.ops.models import AuditEvent
            AuditEvent.objects.create(
                company=user.company,
                actor=user,
                action=f"section.unlock.{section}",
                entity_type="Section",
                entity_id=section,
                summary=f"Password-verified unlock of the {section} section",
                ip_address=self._client_ip(request),
            )
        except Exception:
            pass

        return Response({"section": section, "unlocked": True, "role": user.role})

    @staticmethod
    def _client_ip(request):
        xff = request.META.get("HTTP_X_FORWARDED_FOR")
        if xff:
            return xff.split(",")[0].strip()
        return request.META.get("REMOTE_ADDR")


class RolePermissionsView(APIView):
    """Read and update the company-level role → module → actions matrix.

    - GET returns { roles, modules, actions, lockedRoles }.
    - POST accepts { roles: { <roleKey>: { <module>: [action, …] } } } and
      persists the overrides into CompanySettings.data["rolePermissions"].
    - Locked roles (owner) are always returned with the full default matrix
      and are never written by POST — that guarantees the company always has
      at least one account with complete access.
    """
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]

    def get(self, request):
        from .permissions import MODULES, ALL_ACTIONS, LOCKED_ROLES, permissions_for_company

        company = request.user.company
        roles: dict[str, dict[str, list[str]]] = {}
        for key, _label in ROLE_CHOICES:
            roles[key] = permissions_for_company(company, key)
        return Response({
            "roles": roles,
            "modules": MODULES,
            "actions": ALL_ACTIONS,
            "lockedRoles": list(LOCKED_ROLES),
        })

    def post(self, request):
        from .permissions import MODULES, ALL_ACTIONS, LOCKED_ROLES
        from apps.ops.models import CompanySettings

        company = request.user.company
        incoming = request.data.get("roles", {})
        if not isinstance(incoming, dict):
            return Response({"detail": "roles must be an object."}, status=400)

        valid_roles = {key for key, _ in ROLE_CHOICES}
        cleaned: dict[str, dict[str, list[str]]] = {}

        for role, modules in incoming.items():
            if role not in valid_roles or role in LOCKED_ROLES:
                continue
            if not isinstance(modules, dict):
                continue
            cleaned[role] = {}
            for module, actions in modules.items():
                if module not in MODULES or not isinstance(actions, list):
                    continue
                cleaned[role][module] = [a for a in actions if a in ALL_ACTIONS]

        settings_obj, _created = CompanySettings.objects.get_or_create(company=company)
        data = dict(settings_obj.data or {})
        data["rolePermissions"] = cleaned
        settings_obj.data = data
        settings_obj.save(update_fields=["data"])

        try:
            from apps.ops.models import AuditEvent
            AuditEvent.objects.create(
                company=company,
                actor=request.user,
                action="settings.role_permissions_updated",
                entity_type="RolePermissions",
                entity_id="company",
                summary=f"Role permissions updated by {request.user.full_name}",
            )
        except Exception:
            pass

        return Response({"ok": True})