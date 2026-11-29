"""Guard: RLS tests are meaningless if the suite runs as a superuser or BYPASSRLS role."""

import pytest
from django.db import connection


@pytest.mark.django_db
def test_database_role_is_subject_to_rls() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        is_super, bypass = cursor.fetchone()
    assert not is_super, "Tests must not run as a PostgreSQL superuser (RLS would be skipped)."
    assert not bypass, "Tests must not run as a BYPASSRLS role."
