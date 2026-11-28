from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken


def issue_tokens(user) -> tuple[str, str]:
    refresh = RefreshToken.for_user(user)
    refresh["tv"] = user.token_version
    refresh["role"] = user.role
    return str(refresh), str(refresh.access_token)


class TenantJWTAuthentication(JWTAuthentication):
    """Rejects tokens issued before a session revocation or for a suspended institution."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        check_user(user, validated_token.get("tv"))
        return user


def check_user(user, token_version):
    if not user.is_active:
        raise AuthenticationFailed("Account disabled.")
    if token_version != user.token_version:
        raise AuthenticationFailed("Session has been revoked. Please sign in again.")
    if user.institution_id and not user.institution.is_active:
        raise AuthenticationFailed("Institution is suspended.")
