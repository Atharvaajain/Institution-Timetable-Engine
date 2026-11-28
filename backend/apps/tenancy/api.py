"""Tenant isolation primitives. The institution always comes from the authenticated user, never the request."""

from rest_framework import permissions, serializers, viewsets
from rest_framework.relations import ManyRelatedField, PrimaryKeyRelatedField

ADMIN, FACULTY, STUDENT, SUPERUSER = "ADMIN", "FACULTY", "STUDENT", "SUPERUSER"


def is_member(user) -> bool:
    return bool(user and user.is_authenticated and user.institution_id and user.role in (ADMIN, FACULTY, STUDENT))


class IsMember(permissions.BasePermission):
    def has_permission(self, request, view):
        return is_member(request.user)


class IsAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return is_member(request.user) and request.user.role == ADMIN


class IsAdminOrReadOnly(permissions.BasePermission):
    def has_permission(self, request, view):
        if not is_member(request.user):
            return False
        return request.method in permissions.SAFE_METHODS or request.user.role == ADMIN


def scope_related_fields(serializer, institution_id):
    for field in serializer.fields.values():
        rel = field.child_relation if isinstance(field, ManyRelatedField) else field
        if isinstance(rel, PrimaryKeyRelatedField) and not rel.read_only and rel.queryset is not None:
            if any(f.name == "institution" for f in rel.queryset.model._meta.fields):
                rel.queryset = rel.queryset.filter(institution_id=institution_id)


class TenantSerializer(serializers.ModelSerializer):
    """Restricts every writable relation to the requesting user's institution: foreign ids read as 'not found'."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None and getattr(request.user, "is_authenticated", False):
            scope_related_fields(self, request.user.institution_id)

    @property
    def institution_id(self):
        return self.context["request"].user.institution_id


class TenantViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAdminOrReadOnly]

    def get_queryset(self):
        return self.queryset.filter(institution_id=self.request.user.institution_id)

    def perform_create(self, serializer):
        serializer.save(institution_id=self.request.user.institution_id)
