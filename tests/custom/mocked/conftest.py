import typing

import httpx
import pytest

from sayari.base_client import AsyncBaseClient, BaseClient

from .support import BASE_URL, TEST_TOKEN, FakeApi


class NetworkBlocked(AssertionError):
    pass


@pytest.fixture(autouse=True)
def block_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    # Patching the transports also catches the OAuth provider's internal client, which ignores injected clients.
    def refuse_sync(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        raise NetworkBlocked(f"real network call attempted: {request.method} {request.url}")

    async def refuse_async(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        raise NetworkBlocked(f"real network call attempted: {request.method} {request.url}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse_sync)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse_async)


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> typing.List[float]:
    recorded_delays: typing.List[float] = []

    def fake_sleep(seconds: float) -> None:
        recorded_delays.append(seconds)

    async def fake_async_sleep(seconds: float) -> None:
        recorded_delays.append(seconds)

    monkeypatch.setattr("sayari.core.http_client.time.sleep", fake_sleep)
    monkeypatch.setattr("sayari.core.http_client.asyncio.sleep", fake_async_sleep)
    return recorded_delays


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


@pytest.fixture
def client(api: FakeApi) -> BaseClient:
    return BaseClient(
        base_url=BASE_URL,
        client_id="unused-client-id",
        client_secret="unused-client-secret",
        httpx_client=api.sync_client(),
        _token_getter_override=lambda: TEST_TOKEN,
    )


@pytest.fixture
def async_client(api: FakeApi) -> AsyncBaseClient:
    return AsyncBaseClient(
        base_url=BASE_URL,
        client_id="unused-client-id",
        client_secret="unused-client-secret",
        httpx_client=api.async_client(),
        _token_getter_override=lambda: TEST_TOKEN,
    )
