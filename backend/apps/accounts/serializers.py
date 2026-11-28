from django.contrib.auth import password_validation
from django.utils import timezone
from rest_framework import serializers

from apps.tenancy.api import TenantSerializer

from .models import Invitation, Role, User


class MeSerializer(serializers.ModelSerializer):
    institution = serializers.SerializerMethodField()
    faculty_id = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "full_name", "role", "institution", "batch", "faculty_id"]

    def get_institution(self, obj):
        i = obj.institution
        return {"id": str(i.id), "name": i.name, "code": i.code, "timezone": i.timezone} if i else None

    def get_faculty_id(self, obj):
        f = getattr(obj, "faculty_profile", None)
        return str(f.id) if f else None


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)


class RegisterSerializer(serializers.Serializer):
    code = serializers.CharField()
    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True)

    def validate_email(self, value):
        value = value.lower()
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value

    def validate(self, attrs):
        password_validation.validate_password(attrs["password"], User(email=attrs["email"], full_name=attrs["full_name"]))
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        user = self.context["request"].user
        if not user.check_password(attrs["current_password"]):
            raise serializers.ValidationError({"current_password": "Incorrect password."})
        password_validation.validate_password(attrs["new_password"], user)
        return attrs


class InvitationSerializer(TenantSerializer):
    code = serializers.CharField(read_only=True)
    is_usable = serializers.BooleanField(read_only=True)
    expires_at = serializers.DateTimeField(required=False)

    class Meta:
        model = Invitation
        fields = ["id", "role", "batch", "faculty", "expires_at", "max_uses", "uses", "revoked_at", "note", "code_hint",
                  "is_usable", "code", "created_at"]
        read_only_fields = ["uses", "revoked_at", "code_hint", "created_at"]

    def validate(self, attrs):
        role = attrs.get("role")
        if role == Role.STUDENT and not attrs.get("batch"):
            raise serializers.ValidationError({"batch": "Student invitations must be bound to a batch."})
        if role == Role.FACULTY:
            fac = attrs.get("faculty")
            if not fac:
                raise serializers.ValidationError({"faculty": "Faculty invitations must be bound to a faculty record."})
            if fac.user_id:
                raise serializers.ValidationError({"faculty": "This faculty member already has an account."})
            attrs["max_uses"] = 1
        if role != Role.STUDENT:
            attrs["batch"] = None
        if role != Role.FACULTY:
            attrs["faculty"] = None
        attrs.setdefault("expires_at", timezone.now() + timezone.timedelta(days=14))
        return attrs


class UserSerializer(TenantSerializer):
    class Meta:
        model = User
        fields = ["id", "email", "full_name", "role", "batch", "is_active", "date_joined", "last_login"]
        read_only_fields = ["email", "date_joined", "last_login"]

    def validate_role(self, value):
        if value == Role.SUPERUSER:
            raise serializers.ValidationError("Not allowed.")
        return value
