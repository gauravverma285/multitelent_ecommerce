from __future__ import annotations

import pytest
import yaml  # type: ignore[import-untyped]

from core.ids import uuid7

from .conftest import host


def test_uuid7_version_variant_and_ordering() -> None:
    ids = [uuid7() for _ in range(2000)]
    assert all(i.version == 7 and i.variant == "specified in RFC 4122" for i in ids)
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)


@pytest.mark.django_db
def test_request_id_is_echoed_or_generated(client, tenant_a) -> None:
    r = client.get(
        "/api/v1/store/bootstrap", HTTP_HOST=host("alpha"), HTTP_X_REQUEST_ID="abc12345-x"
    )
    assert r["X-Request-ID"] == "abc12345-x"
    r2 = client.get("/api/v1/store/bootstrap", HTTP_HOST=host("alpha"), HTTP_X_REQUEST_ID="<bad>")
    assert r2["X-Request-ID"] != "<bad>" and len(r2["X-Request-ID"]) == 36


@pytest.mark.django_db
@pytest.mark.parametrize("ns", ["platform", "admin", "store"])
def test_openapi_schema_generates(client, ns) -> None:
    r = client.get(f"/api/schema/{ns}", HTTP_HOST="localhost")
    assert r.status_code == 200
    schema = yaml.safe_load(r.content)
    paths = schema["paths"]
    assert paths and all(p.startswith(f"/api/v1/{ns}/") for p in paths)
