import uuid

import httpx
import pytest
from common_errors import UpstreamServiceError

from app.services.clients.identity_client import HttpPeopleDirectory

TID = uuid.uuid4()
UID = uuid.uuid4()


def directory(handler):
    return HttpPeopleDirectory("http://identity.test/", "internal-token",
                               httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_lists_and_resolves_people_with_internal_token():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["x-internal-token"] == "internal-token"
        assert request.headers["x-tenant-id"] == str(TID)
        if request.url.path == "/internal/v1/users":
            return httpx.Response(200, json=[{"user_id": str(UID), "email": "a@x.io", "full_name": " "}])
        if request.url.path.endswith(str(UID)):
            return httpx.Response(200, json={"user_id": str(UID), "tenant_id": str(TID), "email": "a@x.io",
                                             "full_name": "Ann", "is_active": True})
        return httpx.Response(404)

    d = directory(handler)
    people = await d.list_people(TID, "a")
    assert people[0].name == "a@x.io" and seen[0].url.params["q"] == "a"
    assert (await d.get_person(TID, UID)).name == "Ann"
    assert await d.get_person(TID, uuid.uuid4()) is None


async def test_inactive_or_foreign_people_and_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/v1/users":
            return httpx.Response(500)
        return httpx.Response(200, json={"user_id": str(UID), "tenant_id": str(uuid.uuid4()), "email": "b@x.io",
                                         "full_name": None, "is_active": True})

    d = directory(handler)
    assert await d.get_person(TID, UID) is None  # belongs to another tenant
    with pytest.raises(UpstreamServiceError):
        await d.list_people(TID, None)
    with pytest.raises(UpstreamServiceError):
        await directory(lambda r: httpx.Response(503)).get_person(TID, UID)

    def broken(request):
        raise httpx.ConnectError("down")
    with pytest.raises(UpstreamServiceError):
        await directory(broken).list_people(TID, None)
    owned = HttpPeopleDirectory("http://127.0.0.1:9", "t")  # no shared client: opens and closes its own
    with pytest.raises(UpstreamServiceError):
        await owned.list_people(TID, None)
