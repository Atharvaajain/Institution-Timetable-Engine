from django.conf import settings
from django.contrib.auth import authenticate
from django.db import transaction
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.tenancy.api import IsAdmin

from .authentication import check_user, issue_tokens
from .models import Invitation, Role, User, hash_code
from .serializers import (
    ChangePasswordSerializer,
    InvitationSerializer,
    LoginSerializer,
    MeSerializer,
    RegisterSerializer,
    UserSerializer,
)

COOKIE = settings.REFRESH_COOKIE


def _token_response(user, request, code=status.HTTP_200_OK):
    refresh, access = issue_tokens(user)
    resp = Response({"access": access, "user": MeSerializer(user).data}, status=code)
    resp.set_cookie(COOKIE["name"], refresh, max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
                    path=COOKIE["path"], secure=COOKIE["secure"], httponly=True, samesite=COOKIE["samesite"])
    return resp


class PublicAuthView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "auth"

    def get_authenticate_header(self, request):
        return 'Bearer realm="api"'  # makes AuthenticationFailed a 401, not a 403


class AccountLoginThrottle(SimpleRateThrottle):
    """Per-account limit on sign-in attempts (brute force), independent of shared campus IP addresses."""

    scope = "login"

    def get_cache_key(self, request, view):
        email = str(request.data.get("email", "")).strip().lower() if hasattr(request, "data") else ""
        return self.cache_format % {"scope": self.scope, "ident": email} if email else None


class LoginView(PublicAuthView):
    throttle_classes = [ScopedRateThrottle, AccountLoginThrottle]

    def post(self, request):
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = authenticate(request, email=s.validated_data["email"].lower(), password=s.validated_data["password"])
        if not user or user.role == Role.SUPERUSER:
            raise AuthenticationFailed("Invalid email or password.")
        check_user(user, user.token_version)
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])
        return _token_response(user, request)


class RefreshView(PublicAuthView):
    throttle_scope = "refresh"

    def post(self, request):
        raw = request.COOKIES.get(COOKIE["name"])
        if not raw:
            raise AuthenticationFailed("No session.")
        try:
            token = RefreshToken(raw)
            user = User.objects.select_related("institution").get(id=token["user_id"])
            check_user(user, token.get("tv"))
            token.blacklist()
        except (TokenError, User.DoesNotExist) as exc:
            raise AuthenticationFailed("Session expired.") from exc
        return _token_response(user, request)


class LogoutView(PublicAuthView):
    throttle_scope = None

    def post(self, request):
        raw = request.COOKIES.get(COOKIE["name"])
        if raw:
            try:
                RefreshToken(raw).blacklist()
            except TokenError:
                pass
        resp = Response(status=status.HTTP_204_NO_CONTENT)
        resp.delete_cookie(COOKIE["name"], path=COOKIE["path"], samesite=COOKIE["samesite"])
        return resp


class RegisterView(PublicAuthView):
    """Sign-up is only possible with an invitation code; institution and role come from the invitation."""

    @transaction.atomic
    def post(self, request):
        s = RegisterSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        inv = (Invitation.objects.select_for_update(of=("self",)).select_related("institution", "faculty")
               .filter(code_hash=hash_code(d["code"])).first())
        if not inv or not inv.is_usable or not inv.institution.is_active:
            raise ValidationError({"code": "This invitation code is invalid or has expired."})
        if inv.faculty_id and inv.faculty.user_id:
            raise ValidationError({"code": "This invitation has already been used."})
        user = User.objects.create_user(d["email"], d["password"], full_name=d["full_name"], role=inv.role,
                                        institution=inv.institution, batch=inv.batch)
        if inv.faculty_id:
            inv.faculty.user = user
            inv.faculty.save(update_fields=["user"])
        inv.uses += 1
        inv.save(update_fields=["uses"])
        return _token_response(user, request, status.HTTP_201_CREATED)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(MeSerializer(request.user).data)


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        s = ChangePasswordSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        user = request.user
        user.set_password(s.validated_data["new_password"])
        user.token_version += 1  # sign out every other session
        user.save(update_fields=["password", "token_version"])
        return _token_response(user, request)


class InvitationViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = InvitationSerializer
    permission_classes = [IsAdmin]
    filterset_fields = ["role", "batch", "faculty"]

    def get_queryset(self):
        return Invitation.objects.filter(institution_id=self.request.user.institution_id)

    def perform_create(self, serializer):
        code = Invitation.new_code()
        inv = serializer.save(institution_id=self.request.user.institution_id, created_by=self.request.user,
                              code_hash=hash_code(code), code_hint=code[-4:])
        inv.code = code  # shown once; only the hash is stored

    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        inv = self.get_object()
        inv.revoked_at = timezone.now()
        inv.save(update_fields=["revoked_at"])
        return Response(self.get_serializer(inv).data)


class UserViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = UserSerializer
    permission_classes = [IsAdmin]
    filterset_fields = ["role", "batch", "is_active"]
    search_fields = ["email", "full_name"]

    def get_queryset(self):
        return User.objects.filter(institution_id=self.request.user.institution_id)

    def perform_update(self, serializer):
        before = serializer.instance
        changed = {k for k in ("role", "is_active") if k in serializer.validated_data
                   and serializer.validated_data[k] != getattr(before, k)}
        if before.pk == self.request.user.pk and changed:
            raise ValidationError("You cannot change your own role or status.")
        user = serializer.save()
        if changed:
            user.revoke_sessions()
