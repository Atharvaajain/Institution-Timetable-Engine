import pytest
from rest_framework.test import APIClient

from apps.academics.demo import create_demo_institution


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def demo(db):
    return create_demo_institution()


@pytest.fixture
def other(db):
    return create_demo_institution(code="other", name="Other College", admin_email="admin@other.edu", n_batches=3)


@pytest.fixture
def admin_client(demo):
    return client_for(demo["admin"])
