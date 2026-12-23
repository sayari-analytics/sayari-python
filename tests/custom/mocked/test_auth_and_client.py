"""OAuth token handling and the hand-written ``sayari.client`` module, all against a mocked API.

``Sayari``/``AsyncSayari`` fetch their bearer token through an ``OAuthTokenProvider`` that builds its own
``httpx.Client`` (it ignores the ``httpx_client`` passed in). ``connect_token_api`` reaches that provider and
points its client at a second fake API, so the whole token-then-call flow runs without the network. The
package conftest fails any request that is not mocked.

Note on "token refresh": the SDK refreshes on expiry (expires_in minus a two-minute buffer). It does not
re-authenticate when the API answers 401; that surfaces to the caller as ``Unauthorized``.
"""

import datetime as dt
import queue
import types
import typing

import httpx
import pytest

from sayari.client import (
    AsyncSayari,
    Sayari,
    encode_record_id,
    map_csv,
    process_row,
    resolve_entity,
)
from sayari.core.api_error import ApiError
from sayari.core.client_wrapper import AsyncClientWrapper, SyncClientWrapper
from sayari.core.oauth_token_provider import OAuthTokenProvider
from sayari.entity.types.entity_summary_response import EntitySummaryResponse
from sayari.environment import SayariEnvironment
from sayari.info.types.usage_response import UsageResponse
from sayari.resolution.types.resolution_response import ResolutionResponse
from sayari.resolution.types.resolution_result import ResolutionResult
from sayari.shared_errors.errors.bad_request import BadRequest
from sayari.shared_errors.errors.internal_server_error import InternalServerError
from sayari.shared_errors.errors.unauthorized import Unauthorized

from .schema_payloads import minimal_instance
from .support import BASE_URL, FakeApi, raised

USAGE_OK = minimal_instance(UsageResponse)
TOKEN_BODY = {
    "client_id": "my-client-id",
    "client_secret": "my-client-secret",
    "audience": "sayari.com",
    "grant_type": "client_credentials",
}


def token_response(token: str, expires_in: int = 3600) -> typing.Dict[str, typing.Any]:
    return {"access_token": token, "expires_in": expires_in, "token_type": "Bearer"}


class Clock:
    """A controllable stand-in for ``datetime`` inside the token provider module."""

    def __init__(self) -> None:
        self.now_value = dt.datetime(2024, 5, 1, 12, 0, 0)

    def advance(self, **delta: float) -> None:
        self.now_value += dt.timedelta(**delta)

    def now(self) -> dt.datetime:
        return self.now_value


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    c = Clock()
    fake_dt = types.SimpleNamespace(datetime=types.SimpleNamespace(now=c.now), timedelta=dt.timedelta)
    monkeypatch.setattr("sayari.core.oauth_token_provider.dt", fake_dt)
    return c


@pytest.fixture
def token_api() -> FakeApi:
    return FakeApi()


def token_provider_of(client: typing.Union[Sayari, AsyncSayari]) -> OAuthTokenProvider:
    """The OAuthTokenProvider behind a client: its wrapper's token supplier is the bound ``get_token``."""
    token = client._client_wrapper._token
    assert isinstance(token, types.MethodType), f"expected a bound get_token, got {token!r}"
    provider = token.__self__
    assert isinstance(provider, OAuthTokenProvider)
    return provider


def connect_token_api(client: typing.Union[Sayari, AsyncSayari], token_api: FakeApi) -> OAuthTokenProvider:
    provider = token_provider_of(client)
    provider._auth_client._client_wrapper.httpx_client.httpx_client = token_api.sync_client()
    return provider


@pytest.fixture
def sayari(api: FakeApi, token_api: FakeApi) -> Sayari:
    client = Sayari(
        base_url=BASE_URL, client_id="my-client-id", client_secret="my-client-secret", httpx_client=api.sync_client()
    )
    connect_token_api(client, token_api)
    return client


@pytest.fixture
def async_sayari(api: FakeApi, token_api: FakeApi) -> AsyncSayari:
    client = AsyncSayari(
        base_url=BASE_URL, client_id="my-client-id", client_secret="my-client-secret", httpx_client=api.async_client()
    )
    connect_token_api(client, token_api)
    return client


def provider_on(token_api: FakeApi) -> OAuthTokenProvider:
    wrapper = SyncClientWrapper(base_url=BASE_URL, httpx_client=token_api.sync_client(), timeout=30)
    return OAuthTokenProvider(client_id="my-client-id", client_secret="my-client-secret", client_wrapper=wrapper)


class TestOAuthTokenProvider:
    def test_fetches_token_with_client_credentials(self, token_api: FakeApi, clock: Clock) -> None:
        token_api.queue_json(200, token_response("tok-1"))
        assert provider_on(token_api).get_token() == "tok-1"
        sent = token_api.last
        assert (sent.method, sent.path) == ("POST", "/oauth/token")
        assert sent.json() == TOKEN_BODY
        assert "authorization" not in sent.headers  # the token request itself is unauthenticated

    def test_caches_until_two_minutes_before_expiry(self, token_api: FakeApi, clock: Clock) -> None:
        token_api.queue_json(200, token_response("tok-1", expires_in=600)).queue_json(200, token_response("tok-2"))
        provider = provider_on(token_api)
        assert provider.get_token() == "tok-1"
        clock.advance(minutes=7, seconds=59)  # 8 minutes is the cut-off (10 minutes minus the buffer)
        assert provider.get_token() == "tok-1"
        assert len(token_api.requests) == 1
        clock.advance(seconds=2)
        assert provider.get_token() == "tok-2"
        assert len(token_api.requests) == 2

    def test_token_shorter_than_buffer_is_fetched_every_time(self, token_api: FakeApi, clock: Clock) -> None:
        token_api.queue_json(200, token_response("short", expires_in=60))
        provider = provider_on(token_api)
        provider.get_token()
        provider.get_token()
        assert len(token_api.requests) == 2

    def test_rejected_credentials_raise_unauthorized(self, token_api: FakeApi, clock: Clock) -> None:
        token_api.queue_json(401, {"error": "access_denied", "error_description": "Unauthorized"})
        with pytest.raises(Unauthorized) as excinfo:
            provider_on(token_api).get_token()
        err = raised(excinfo, Unauthorized)
        assert err.status_code == 401
        assert err.body == {"error": "access_denied", "error_description": "Unauthorized"}

    def test_bad_request_and_server_error(self, token_api: FakeApi, clock: Clock) -> None:
        token_api.queue_json(400, {"error": "invalid_request"}).queue_json(500, {"error": "server"})
        provider = provider_on(token_api)
        with pytest.raises(BadRequest):
            provider.get_token()
        with pytest.raises(InternalServerError):
            provider.get_token()

    def test_non_json_gateway_error_raises_api_error_with_text(self, token_api: FakeApi, clock: Clock) -> None:
        token_api.queue_text(502, "Bad Gateway")
        with pytest.raises(ApiError) as excinfo:
            provider_on(token_api).get_token()
        err = raised(excinfo, ApiError)
        assert type(err) is ApiError
        assert (err.status_code, err.body) == (502, "Bad Gateway")

    def test_failed_refresh_keeps_failing_until_auth_recovers(self, token_api: FakeApi, clock: Clock) -> None:
        token_api.queue_json(200, token_response("tok-1", expires_in=300))
        token_api.queue_json(503, {"message": "down"})
        token_api.queue_json(200, token_response("tok-2"))
        provider = provider_on(token_api)
        assert provider.get_token() == "tok-1"
        clock.advance(minutes=10)
        with pytest.raises(ApiError):
            provider.get_token()
        assert provider.get_token() == "tok-2"


class TestSayariTokenFlow:
    def test_first_call_fetches_token_then_sends_bearer(
        self, api: FakeApi, token_api: FakeApi, sayari: Sayari, clock: Clock
    ) -> None:
        token_api.queue_json(200, token_response("live-token"))
        api.queue_json(200, USAGE_OK)
        assert isinstance(sayari.info.get_usage(), UsageResponse)
        assert token_api.last.json() == TOKEN_BODY
        assert str(token_api.last.url) == f"{BASE_URL}/oauth/token"
        assert api.last.headers["authorization"] == "Bearer live-token"

    def test_token_is_reused_across_calls(self, api: FakeApi, token_api: FakeApi, sayari: Sayari, clock: Clock) -> None:
        token_api.queue_json(200, token_response("live-token"))
        api.queue_json(200, USAGE_OK)
        for _ in range(3):
            sayari.info.get_usage()
        assert len(token_api.requests) == 1
        assert [r.headers["authorization"] for r in api.requests] == ["Bearer live-token"] * 3

    def test_expired_token_is_refreshed_before_next_call(
        self, api: FakeApi, token_api: FakeApi, sayari: Sayari, clock: Clock
    ) -> None:
        token_api.queue_json(200, token_response("first", expires_in=3600))
        token_api.queue_json(200, token_response("second", expires_in=3600))
        api.queue_json(200, USAGE_OK)
        sayari.info.get_usage()
        clock.advance(hours=1)
        sayari.info.get_usage()
        assert [r.headers["authorization"] for r in api.requests] == ["Bearer first", "Bearer second"]

    def test_token_failure_stops_the_api_call(
        self, api: FakeApi, token_api: FakeApi, sayari: Sayari, clock: Clock
    ) -> None:
        token_api.queue_json(401, {"error": "access_denied"})
        with pytest.raises(Unauthorized):
            sayari.info.get_usage()
        assert api.requests == []

    def test_api_401_is_raised_without_reauthenticating(
        self, api: FakeApi, token_api: FakeApi, sayari: Sayari, clock: Clock
    ) -> None:
        token_api.queue_json(200, token_response("revoked"))
        api.queue_json(401, {"status": 401, "message": ["token revoked"], "success": False})
        with pytest.raises(Unauthorized):
            sayari.info.get_usage()
        assert len(token_api.requests) == 1
        assert len(api.requests) == 1

    async def test_async_client_uses_the_same_token_flow(
        self, api: FakeApi, token_api: FakeApi, async_sayari: AsyncSayari, clock: Clock
    ) -> None:
        token_api.queue_json(200, token_response("async-token"))
        api.queue_json(200, USAGE_OK)
        assert isinstance(await async_sayari.info.get_usage(), UsageResponse)
        assert isinstance(await async_sayari.info.get_usage(), UsageResponse)
        assert len(token_api.requests) == 1
        assert [r.headers["authorization"] for r in api.requests] == ["Bearer async-token"] * 2


class TestClientConstruction:
    @pytest.mark.parametrize(
        "environment,expected",
        [
            (SayariEnvironment.PRODUCTION, "https://api.sayari.com"),
            (SayariEnvironment.PRODUCTION_UK, "https://api.uk.sayari.com"),
            (SayariEnvironment.DEV, "https://api.internal.sayari.com"),
        ],
    )
    def test_environment_sets_api_and_token_hosts(
        self, environment: SayariEnvironment, expected: str, api: FakeApi, token_api: FakeApi, clock: Clock
    ) -> None:
        client = Sayari(
            client_id="my-client-id",
            client_secret="my-client-secret",
            environment=environment,
            httpx_client=api.sync_client(),
        )
        connect_token_api(client, token_api)
        token_api.queue_json(200, token_response("t"))
        api.queue_json(200, USAGE_OK)
        client.info.get_usage()
        assert str(token_api.last.url) == f"{expected}/oauth/token"
        assert str(api.last.url) == f"{expected}/v1/usage"

    def test_default_environment_is_production(self) -> None:
        client = Sayari(client_id="i", client_secret="s")
        assert client._client_wrapper.get_base_url() == SayariEnvironment.PRODUCTION.value

    def test_base_url_takes_precedence_over_environment(self) -> None:
        client = Sayari(client_id="i", client_secret="s", base_url=BASE_URL, environment=SayariEnvironment.DEV)
        assert client._client_wrapper.get_base_url() == BASE_URL
        provider = token_provider_of(client)
        assert provider._auth_client._client_wrapper.get_base_url() == BASE_URL

    def test_neither_base_url_nor_environment_is_rejected(self) -> None:
        with pytest.raises(Exception, match="base_url or environment"):
            Sayari(client_id="i", client_secret="s", environment=None)  # type: ignore[arg-type]

    def test_default_timeout_is_sixty_seconds_without_custom_client(self) -> None:
        assert Sayari(client_id="i", client_secret="s")._client_wrapper.get_timeout() == 60
        assert Sayari(client_id="i", client_secret="s", timeout=5)._client_wrapper.get_timeout() == 5

    def test_follow_redirects_none_builds_default_clients(self) -> None:
        client = Sayari(client_id="i", client_secret="s", follow_redirects=None)
        assert client._client_wrapper.httpx_client.httpx_client.follow_redirects is False
        async_client = AsyncSayari(client_id="i", client_secret="s", follow_redirects=None)
        assert async_client._client_wrapper.httpx_client.httpx_client.follow_redirects is False

    def test_async_client_wires_async_transport(self) -> None:
        client = AsyncSayari(client_id="i", client_secret="s", timeout=9)
        assert isinstance(client._client_wrapper, AsyncClientWrapper)
        assert isinstance(client._client_wrapper.httpx_client.httpx_client, httpx.AsyncClient)
        assert client._client_wrapper.get_timeout() == 9
        for resource in ("entity", "search", "resolution", "traversal", "project_entity"):
            assert type(getattr(client, resource)).__name__.startswith("Async")


def resolution_payload(*matches: typing.Tuple[str, float]) -> typing.Dict[str, typing.Any]:
    payload = minimal_instance(ResolutionResponse)
    base_match = minimal_instance(ResolutionResult)
    payload["data"] = [{**base_match, "entity_id": entity_id, "score": score} for entity_id, score in matches]
    return payload


def summary_payload(entity_id: str, risk: typing.Dict[str, typing.Any]) -> typing.Dict[str, typing.Any]:
    return {**minimal_instance(EntitySummaryResponse), "id": entity_id, "risk": risk}


RISK_VALUE = {"value": True, "metadata": {}, "level": "critical"}


class TestCsvHelpers:
    def test_map_csv_normalises_headers_and_groups_repeats(self) -> None:
        mapping = map_csv(["Name", "name ", "Country", "Date Of Birth", "IDENTIFIER", "address", "contact", "Type"])
        assert mapping == {
            "name": [0, 1],
            "country": [2],
            "dateofbirth": [3],
            "identifier": [4],
            "address": [5],
            "contact": [6],
            "type": [7],
        }

    def test_map_csv_rejects_unknown_column(self) -> None:
        with pytest.raises(Exception, match="does not map to a resolution field"):
            map_csv(["Name", "Favourite colour"])

    @pytest.mark.parametrize(
        "record_id,expected",
        [
            ("plain", "plain"),
            ("a/b/c", "a%2Fb%2Fc"),
            ("with space&q=1", "with%20space%26q%3D1"),
            ("münchen", "m%C3%BCnchen"),
        ],
    )
    def test_encode_record_id(self, record_id: str, expected: str) -> None:
        assert encode_record_id(record_id) == expected

    def test_resolve_entity_sends_every_mapped_column_and_picks_top_score(
        self, api: FakeApi, sayari: Sayari, token_api: FakeApi, clock: Clock
    ) -> None:
        token_api.queue_json(200, token_response("t"))
        api.queue_json(200, resolution_payload(("low", 10.0), ("best", 87.5), ("mid", 40.0)))
        header = ["Name", "Name", "Identifier", "Country", "Address", "Date of Birth", "Contact", "Type"]
        row = ["ACME", "ACME Corp", "12345", "USA", "1 Main St", "1970-01-01", "a@b.c", "company"]
        assert resolve_entity(sayari, map_csv(header), row) == "best"
        sent = api.last
        assert (sent.method, sent.path) == ("GET", "/v1/resolution")
        assert sorted(sent.query) == sorted(
            [
                ("name", "ACME"),
                ("name", "ACME Corp"),
                ("identifier", "12345"),
                ("country", "USA"),
                ("address", "1 Main St"),
                ("date_of_birth", "1970-01-01"),
                ("contact", "a@b.c"),
                ("type", "company"),
            ]
        )

    def test_resolve_entity_without_matches_returns_none(
        self, api: FakeApi, sayari: Sayari, token_api: FakeApi, clock: Clock
    ) -> None:
        token_api.queue_json(200, token_response("t"))
        api.queue_json(200, resolution_payload())
        assert resolve_entity(sayari, map_csv(["Name"]), ["Nobody"]) is None
        assert api.last.query == [("name", "Nobody")]


class TestProcessRow:
    """``process_row`` normally runs in a forked worker; here it runs in-process so its logic is measured."""

    def run(self, client: Sayari, rows: typing.List[typing.List[str]], ignored: frozenset = frozenset()) -> list:
        todo: "queue.Queue[typing.Optional[list]]" = queue.Queue()
        results: "queue.Queue[typing.Optional[dict]]" = queue.Queue()
        for row in rows:
            todo.put(row)
        todo.put(None)
        assert process_row(client, map_csv(["Name"]), todo, results, ignored) is True
        out = []
        while not results.empty():
            out.append(results.get_nowait())
        return out

    def test_sorts_rows_into_risky_non_risky_and_unresolved(
        self, api: FakeApi, sayari: Sayari, token_api: FakeApi, clock: Clock
    ) -> None:
        token_api.queue_json(200, token_response("t"))
        api.queue_json(200, resolution_payload(("ent_risky", 90.0)))
        api.queue_json(200, summary_payload("ent_risky", {"sanctioned": RISK_VALUE}))
        api.queue_json(200, resolution_payload())
        api.queue_json(200, resolution_payload(("ent_clean", 70.0)))
        api.queue_json(200, summary_payload("ent_clean", {}))
        out = self.run(sayari, [["Risky Co"], ["Ghost Co"], ["Clean Co"]])
        assert [list(r) if r else None for r in out] == [["risky"], ["unresolved"], ["non_risky"], None]
        assert out[0]["risky"].id == "ent_risky"
        assert out[1]["unresolved"] == ["Ghost Co"]
        assert out[2]["non_risky"].id == "ent_clean"
        assert [r.path for r in api.requests] == [
            "/v1/resolution",
            "/v1/entity_summary/ent_risky",
            "/v1/resolution",
            "/v1/resolution",
            "/v1/entity_summary/ent_clean",
        ]

    def test_ignored_risk_factors_do_not_count(
        self, api: FakeApi, sayari: Sayari, token_api: FakeApi, clock: Clock
    ) -> None:
        token_api.queue_json(200, token_response("t"))
        api.queue_json(200, resolution_payload(("ent_c", 90.0)))
        api.queue_json(200, summary_payload("ent_c", {"cpi_score": RISK_VALUE, "basel_aml": RISK_VALUE}))
        out = self.run(sayari, [["Country Risk Co"]], frozenset({"cpi_score", "basel_aml"}))
        assert list(out[0]) == ["non_risky"]

    def test_api_error_still_signals_done(self, api: FakeApi, sayari: Sayari, token_api: FakeApi, clock: Clock) -> None:
        token_api.queue_json(200, token_response("t"))
        api.queue_json(200, resolution_payload(("ent_x", 90.0)))
        api.queue_json(404, {"status": 404, "message": ["gone"], "success": False})
        todo: "queue.Queue[typing.Optional[list]]" = queue.Queue()
        results: "queue.Queue[typing.Optional[dict]]" = queue.Queue()
        todo.put(["Vanished Co"])
        todo.put(None)
        with pytest.raises(ApiError) as excinfo:
            process_row(sayari, map_csv(["Name"]), todo, results)
        err = raised(excinfo, ApiError)
        assert err.status_code == 404
        assert results.get_nowait() is None
        assert results.empty()
