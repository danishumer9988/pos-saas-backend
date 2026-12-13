from __future__ import annotations
from django.conf import settings
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from .models import User
from .permissions import HasModulePermission
from .serializers import LoginSerializer, PasswordResetRequestSerializer, PasswordResetSerializer, SignupSerializer, UserPublicSerializer
from .tokens import clear_refresh_cookie, issue_tokens


def _cookie_request_origin_allowed(request):
    origin = request.headers.get("Origin")
    # Non-browser clients without an Origin header can still authenticate with
    # an explicit bearer token; cookie-based refresh requests must be trusted.
    if not origin:
        return True
    return origin in getattr(settings, "CORS_ALLOWED_ORIGINS", [])

class IsOwnerOrAdmin(BasePermission):
    message = "Only the company owner or an admin can manage employees and settings."
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role in ("owner", "admin"))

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
            if normalized == "super_admin": normalized = "owner"
            qs = qs.filter(role=normalized)
        if state == "active": qs = qs.filter(is_active=True)
        elif state == "inactive": qs = qs.filter(is_active=False)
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
        return issue_tokens(user, remember=serializer.validated_data.get("remember", False))

class RefreshView(APIView):
    permission_classes = [AllowAny]
    def post(self, request):
        if not _cookie_request_origin_allowed(request):
            return Response({"detail": "Untrusted request origin."}, status=status.HTTP_403_FORBIDDEN)
        token = request.COOKIES.get(settings.REFRESH_COOKIE_NAME)
        if not token: return Response({"detail": "Missing token."}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            refresh = RefreshToken(token)
            user = User.objects.get(id=refresh["user_id"])
            return issue_tokens(user, remember=True)
        except Exception:
            return Response({"detail": "Invalid token."}, status=status.HTTP_401_UNAUTHORIZED)

class MeView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        return Response(UserPublicSerializer(request.user).data)

class LogoutView(APIView):
    permission_classes = [AllowAny]
    def post(self, request):
        if not _cookie_request_origin_allowed(request):
            return Response({"detail": "Untrusted request origin."}, status=status.HTTP_403_FORBIDDEN)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        raw = request.COOKIES.get(settings.REFRESH_COOKIE_NAME)
        if raw:
            try:
                RefreshToken(raw).blacklist()
            except TokenError:
                pass
        clear_refresh_cookie(response)
        return response

class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    def post(self, request):
        return Response({"detail": "Password reset email delivery is not configured. Contact your administrator."}, status=status.HTTP_501_NOT_IMPLEMENTED)

class PasswordResetView(APIView):
    permission_classes = [AllowAny]
    def post(self, request):
        return Response({"detail": "Password reset tokens are not configured."}, status=status.HTTP_501_NOT_IMPLEMENTED)

class TwoFactorView(APIView):
    permission_classes = [AllowAny]
    def post(self, request):
        return Response({"detail": "Two-factor authentication is not enabled for this account."}, status=status.HTTP_501_NOT_IMPLEMENTED)