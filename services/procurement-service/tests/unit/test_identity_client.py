import uuid

import httpx
import pytest
from common_errors import UpstreamServiceError

from app.services.clients.identity_client import HttpPeopleDirectory

T, U = uuid.uuid4(), uuid.uuid4()


def directory(handler) -> HttpPeopleDirectory:
    return HttpPeopleDirectory("http://identity", "tok", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_lists_and_gets_people_with_service_token():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        user = {"user_id": str(U), "tenant_id": str(T), "email": "a@x.io", "full_name": "", "is_active": True}
        return httpx.Response(200, json=[user] if req.url.path.endswith("/users") else user)

    d = directory(handler)
    people = await d.list_people(T, "a")
    assert people[0].name == "a@x.io" and seen[0].url.params["q"] == "a"
    assert (await d.get_person(T, U)).user_id == U
    assert seen[1].headers["x-internal-token"] == "tok" and seen[1].headers["x-tenant-id"] == str(T)


async def test_missing_inactive_and_errors():
    d = directory(lambda req: httpx.Response(404))
    assert await d.get_person(T, U) is None
    inactive = directory(lambda req: httpx.Response(200, json={"user_id": str(U), "email": "a@x", "is_active": False}))
    assert await inactive.get_person(T, U) is None
    broken = directory(lambda req: httpx.Response(500))
    with pytest.raises(UpstreamServiceError):
        await broken.list_people(T, None)
    with pytest.raises(UpstreamServiceError):
        await broken.get_person(T, U)

    def boom(req):
        raise httpx.ConnectError("down")
    with pytest.raises(UpstreamServiceError):
        await directory(boom).list_people(T, None)
