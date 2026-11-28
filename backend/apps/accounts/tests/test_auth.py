import datetime as dt

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.academics.models import Batch, Faculty
from apps.accounts.models import Invitation, User
from conftest import client_for

PW = "demo-pass-2026"


def login(email="admin@demo.edu", password=PW):
    c = APIClient()
    return c, c.post("/api/v1/auth/login/", {"email": email, "password": password}, format="json")


def bearer(token):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return c


def test_login_me_refresh_logout(demo):
    c, r = login()
    assert r.status_code == 200 and r.data["user"]["role"] == "ADMIN"
    cookie = r.cookies["tt_refresh"]
    assert cookie["httponly"] and cookie["samesite"] == "Strict"
    assert bearer(r.data["access"]).get("/api/v1/auth/me/").data["institution"]["code"] == "demo"
    old_refresh = cookie.value
    r2 = c.post("/api/v1/auth/refresh/")
    assert r2.status_code == 200 and r2.data["access"]
    reuse = APIClient()
    reuse.cookies["tt_refresh"] = old_refresh
    assert reuse.post("/api/v1/auth/refresh/").status_code == 401  # rotated tokens are blacklisted
    assert c.post("/api/v1/auth/logout/").status_code == 204
    after = APIClient()
    after.cookies["tt_refresh"] = r2.cookies["tt_refresh"].value
    assert after.post("/api/v1/auth/refresh/").status_code == 401


def test_bad_password_and_superuser_rejected(demo, db):
    assert login(password="wrong")[1].status_code == 401
    User.objects.create_superuser("root@platform.io", "Sup3r-secret!")
    assert login("root@platform.io", "Sup3r-secret!")[1].status_code == 401


def test_revoked_sessions_reject_access_tokens(demo):
    _, r = login()
    demo["admin"].revoke_sessions()
    assert bearer(r.data["access"]).get("/api/v1/auth/me/").status_code == 401


def test_suspended_institution_blocks_access(demo):
    _, r = login()
    demo["institution"].is_active = False
    demo["institution"].save()
    assert bearer(r.data["access"]).get("/api/v1/auth/me/").status_code == 401


def test_student_invitation_flow(demo, admin_client):
    batch = Batch.objects.filter(term=demo["term"], parent__isnull=True).first()
    r = admin_client.post("/api/v1/invitations/", {"role": "STUDENT", "batch": str(batch.id), "max_uses": 2}, format="json")
    assert r.status_code == 201 and len(r.data["code"]) == 14
    code = r.data["code"]
    assert "code" not in admin_client.get("/api/v1/invitations/").data["results"][0]  # shown once only
    anon = APIClient()
    body = {"code": code.lower(), "email": "s1@demo.edu", "full_name": "Student One", "password": "Str0ng-pass!"}
    r = anon.post("/api/v1/auth/register/", body, format="json")
    assert r.status_code == 201 and r.data["user"]["role"] == "STUDENT"
    s1 = User.objects.get(email="s1@demo.edu")
    assert s1.institution_id == demo["institution"].id and s1.batch_id == batch.id
    assert anon.post("/api/v1/auth/register/", {**body, "email": "s2@demo.edu"}, format="json").status_code == 201
    assert anon.post("/api/v1/auth/register/", {**body, "email": "s3@demo.edu"}, format="json").status_code == 400


def test_faculty_invitation_links_record_and_rejects_bad_codes(demo, admin_client):
    fac = Faculty.objects.filter(institution=demo["institution"]).first()
    assert admin_client.post("/api/v1/invitations/", {"role": "FACULTY"}, format="json").status_code == 400
    code = admin_client.post("/api/v1/invitations/", {"role": "FACULTY", "faculty": str(fac.id)}, format="json").data["code"]
    r = APIClient().post("/api/v1/auth/register/", {"code": code, "email": "f@demo.edu", "full_name": "F",
                                                     "password": "Str0ng-pass!"}, format="json")
    assert r.status_code == 201 and r.data["user"]["faculty_id"] == str(fac.id)
    inv = Invitation.objects.create(institution=demo["institution"], code_hash="x" * 64, code_hint="XXXX", role="ADMIN",
                                    expires_at=timezone.now() - dt.timedelta(days=1))
    assert not inv.is_usable
    r = APIClient().post("/api/v1/auth/register/", {"code": "NOPE-NOPE-NOPE", "email": "z@demo.edu", "full_name": "Z",
                                                     "password": "Str0ng-pass!"}, format="json")
    assert r.status_code == 400


def test_only_admins_manage_invitations_and_role_change_revokes(demo, admin_client):
    user = User.objects.create_user("t@demo.edu", PW, role="FACULTY", institution=demo["institution"])
    assert client_for(user).post("/api/v1/invitations/", {"role": "ADMIN"}, format="json").status_code == 403
    r = admin_client.patch(f"/api/v1/users/{user.id}/", {"role": "STUDENT"}, format="json")
    assert r.status_code == 200
    user.refresh_from_db()
    assert user.role == "STUDENT" and user.token_version == 1
    assert admin_client.patch(f"/api/v1/users/{user.id}/", {"role": "SUPERUSER"}, format="json").status_code == 400


@pytest.mark.parametrize("path", ["/api/v1/rooms/", "/api/v1/terms/"])
def test_superuser_has_no_tenant_api_access(db, path):
    root = User.objects.create_superuser("root@platform.io", "Sup3r-secret!")
    assert client_for(root).get(path).status_code == 403


def test_login_is_rate_limited_per_account(demo):
    c = APIClient()
    codes = [c.post("/api/v1/auth/login/", {"email": "admin@demo.edu", "password": "wrong-pass"}, format="json").status_code
             for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[-1] == 429
    # Another account from the same address is not locked out by someone else's failures.
    assert c.post("/api/v1/auth/login/", {"email": "other@demo.edu", "password": "x"}, format="json").status_code == 401


def test_platform_admin_creates_institution_admin_with_clear_validation(db):
    from django.test import Client

    from apps.tenancy.models import Institution

    root = User.objects.create_superuser("root@platform.test", "Root-pass-2026!")
    c = Client()
    c.force_login(root)
    inst = Institution.objects.create(name="X College", code="x")
    form = {"email": "a@x.edu", "full_name": "A", "role": "ADMIN", "password1": "Str0ng-pass-2026",
            "password2": "Str0ng-pass-2026", "usable_password": "true"}
    r = c.post("/admin/accounts/user/add/", form)
    assert r.status_code == 200 and "must belong to an institution" in r.content.decode()  # form error, not a 500
    r = c.post("/admin/accounts/user/add/", {**form, "institution": inst.pk})
    assert r.status_code == 302 and User.objects.get(email="a@x.edu").institution_id == inst.id
    assert APIClient().post("/api/v1/auth/login/", {"email": "a@x.edu", "password": "Str0ng-pass-2026"},
                            format="json").status_code == 200
