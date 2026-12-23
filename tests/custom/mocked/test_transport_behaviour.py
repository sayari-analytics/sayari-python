"""Retries, back-off, per-request options and timeouts, exercised through real SDK calls.

The retry rules live in the generated ``core/http_client.py``. These tests pin what the SDK does today,
including two behaviours that look like generator bugs. Those are written as strict xfails stating the
behaviour a caller would expect, so a fix upstream turns them into failures that ask for the test to be
promoted.
"""

import datetime as dt
import email.utils
import time
import typing

import httpx
import pytest

from sayari.base_client import AsyncBaseClient, BaseClient
from sayari.core.api_error import ApiError
from sayari.core.http_client import (
    INITIAL_RETRY_DELAY_SECONDS,
    MAX_RETRY_DELAY_SECONDS,
    _parse_retry_after,
    _retry_timeout,
)
from sayari.shared_errors.errors.bad_request import BadRequest
from sayari.shared_errors.errors.internal_server_error import InternalServerError
from sayari.shared_errors.errors.not_found import NotFound
from sayari.shared_errors.errors.rate_limit_exceeded import RateLimitExceeded
from sayari.info.types.usage_response import UsageResponse
from sayari.search.types.entity_search_response import EntitySearchResponse

from .schema_payloads import minimal_instance
from .support import BASE_URL, TEST_TOKEN, FakeApi, raised

USAGE_OK = minimal_instance(UsageResponse)


def _backoff_bounds(retries: int) -> typing.Tuple[float, float]:
    """The jittered exponential back-off window for the given retry counter."""
    base = min(INITIAL_RETRY_DELAY_SECONDS * 2.0**retries, MAX_RETRY_DELAY_SECONDS)
    return base * 0.75, base


class TestSyncRetries:
    def test_no_retry_by_default(self, api: FakeApi, client: BaseClient, sleeps: typing.List[float]) -> None:
        api.queue_json(503, {"message": "unavailable"})
        with pytest.raises(ApiError) as excinfo:
            client.info.get_usage()
        err = raised(excinfo, ApiError)
        assert err.status_code == 503
        assert len(api.requests) == 1
        assert sleeps == []

    @pytest.mark.parametrize("max_retries", [0, 1, 2])
    def test_max_retries_up_to_two_never_retries(
        self, api: FakeApi, client: BaseClient, sleeps: typing.List[float], max_retries: int
    ) -> None:
        # request() starts its retry counter at 2 and retries only while max_retries > counter, so the first
        # two retries a caller asks for are swallowed. Pinned here; see the xfail below for the expectation.
        api.queue_json(503, {"message": "unavailable"})
        with pytest.raises(ApiError):
            client.info.get_usage(request_options={"max_retries": max_retries})
        assert len(api.requests) == 1
        assert sleeps == []

    @pytest.mark.xfail(strict=True, reason="generator bug: retry counter starts at 2, so max_retries=1 sends 1 request")
    def test_max_retries_one_sends_a_second_attempt(
        self, api: FakeApi, client: BaseClient, sleeps: typing.List[float]
    ) -> None:
        api.queue_json(503, {"message": "unavailable"}).queue_json(200, USAGE_OK)
        client.info.get_usage(request_options={"max_retries": 1})
        assert len(api.requests) == 2

    def test_retry_then_success(self, api: FakeApi, client: BaseClient, sleeps: typing.List[float]) -> None:
        api.queue_json(503, {"message": "unavailable"}).queue_json(200, USAGE_OK)
        result = client.info.get_usage(request_options={"max_retries": 3})
        assert isinstance(result, UsageResponse)
        assert len(api.requests) == 2
        low, high = _backoff_bounds(2)
        assert len(sleeps) == 1 and low <= sleeps[0] <= high

    def test_persistent_rate_limit_exhausts_retries_then_raises_typed_error(
        self, api: FakeApi, client: BaseClient, sleeps: typing.List[float]
    ) -> None:
        api.queue_json(429, {"status": 429, "message": ["slow down"], "success": False})
        with pytest.raises(RateLimitExceeded) as excinfo:
            client.info.get_usage(request_options={"max_retries": 5})
        err = raised(excinfo, RateLimitExceeded)
        assert err.status_code == 429
        # Counter runs 2, 3, 4: three retries on top of the first attempt.
        assert len(api.requests) == 4
        assert len(sleeps) == 3
        for counter, delay in zip((2, 3, 4), sleeps):
            low, high = _backoff_bounds(counter)
            assert low <= delay <= high

    def test_backoff_is_capped(self, api: FakeApi, client: BaseClient, sleeps: typing.List[float]) -> None:
        api.queue_json(500, {"message": "boom"})
        with pytest.raises(InternalServerError):
            client.info.get_usage(request_options={"max_retries": 10})
        assert len(api.requests) == 9
        assert max(sleeps) <= MAX_RETRY_DELAY_SECONDS
        assert sleeps[-1] >= MAX_RETRY_DELAY_SECONDS * 0.75

    @pytest.mark.parametrize("status", [408, 409, 429, 500, 502, 503, 504, 520])
    def test_retryable_statuses(
        self, api: FakeApi, client: BaseClient, sleeps: typing.List[float], status: int
    ) -> None:
        api.queue_json(status, {"status": status, "message": ["retry me"], "success": False})
        api.queue_json(200, USAGE_OK)
        assert isinstance(client.info.get_usage(request_options={"max_retries": 3}), UsageResponse)
        assert len(api.requests) == 2

    @pytest.mark.parametrize(
        "status,error", [(400, BadRequest), (401, ApiError), (404, NotFound), (405, ApiError), (422, ApiError)]
    )
    def test_client_errors_are_not_retried(
        self, api: FakeApi, client: BaseClient, sleeps: typing.List[float], status: int, error: type
    ) -> None:
        api.queue_json(status, {"status": status, "message": ["no"], "success": False})
        with pytest.raises(error) as excinfo:
            client.info.get_usage(request_options={"max_retries": 5})
        err = raised(excinfo, ApiError)
        assert err.status_code == status
        assert len(api.requests) == 1
        assert sleeps == []

    def test_retried_request_is_identical(self, api: FakeApi, client: BaseClient, sleeps: typing.List[float]) -> None:
        api.queue_json(502, {"message": "bad gateway"}).queue_json(200, minimal_instance(EntitySearchResponse))
        client.search.search_entity(q="ACME", limit=3, request_options={"max_retries": 3})
        first, second = api.requests
        assert (first.method, first.url, first.body) == (second.method, second.url, second.body)
        assert second.json() == {"q": "ACME"}
        assert second.headers["authorization"] == f"Bearer {TEST_TOKEN}"

    def test_retry_after_seconds_header_is_honoured(
        self, api: FakeApi, client: BaseClient, sleeps: typing.List[float]
    ) -> None:
        api.queue_json(429, {"message": "slow down"}, headers={"retry-after": "7"}).queue_json(200, USAGE_OK)
        client.info.get_usage(request_options={"max_retries": 3})
        assert sleeps == [7.0]

    def test_retry_after_longer_than_cap_falls_back_to_backoff(
        self, api: FakeApi, client: BaseClient, sleeps: typing.List[float]
    ) -> None:
        api.queue_json(429, {"message": "slow down"}, headers={"retry-after": "120"}).queue_json(200, USAGE_OK)
        client.info.get_usage(request_options={"max_retries": 3})
        low, high = _backoff_bounds(2)
        assert len(sleeps) == 1 and low <= sleeps[0] <= high


class TestAsyncRetries:
    async def test_retry_then_success(
        self, api: FakeApi, async_client: AsyncBaseClient, sleeps: typing.List[float]
    ) -> None:
        api.queue_json(503, {"message": "unavailable"}).queue_json(200, USAGE_OK)
        result = await async_client.info.get_usage(request_options={"max_retries": 3})
        assert isinstance(result, UsageResponse)
        assert len(api.requests) == 2
        low, high = _backoff_bounds(2)
        assert len(sleeps) == 1 and low <= sleeps[0] <= high

    async def test_no_retry_by_default(
        self, api: FakeApi, async_client: AsyncBaseClient, sleeps: typing.List[float]
    ) -> None:
        api.queue_json(500, {"message": "boom"})
        with pytest.raises(InternalServerError):
            await async_client.info.get_usage()
        assert len(api.requests) == 1
        assert sleeps == []

    async def test_persistent_failure_exhausts_retries(
        self, api: FakeApi, async_client: AsyncBaseClient, sleeps: typing.List[float]
    ) -> None:
        api.queue_json(429, {"message": "slow down"}, headers={"retry-after": "1"})
        with pytest.raises(RateLimitExceeded):
            await async_client.info.get_usage(request_options={"max_retries": 4})
        assert len(api.requests) == 3
        assert sleeps == [1.0, 1.0]

    async def test_client_errors_are_not_retried(
        self, api: FakeApi, async_client: AsyncBaseClient, sleeps: typing.List[float]
    ) -> None:
        api.queue_json(404, {"status": 404, "message": ["missing"], "success": False})
        with pytest.raises(NotFound):
            await async_client.entity.get_entity("ent_1", request_options={"max_retries": 5})
        assert len(api.requests) == 1


class TestRetryAfterParsing:
    def test_absent(self) -> None:
        assert _parse_retry_after(httpx.Headers()) is None

    @pytest.mark.parametrize("value,expected", [("0", 0.0), ("5", 5.0), (" 12 ", 12.0)])
    def test_integer_seconds(self, value: str, expected: float) -> None:
        assert _parse_retry_after(httpx.Headers({"retry-after": value})) == expected

    def test_http_date_in_future(self) -> None:
        when = email.utils.formatdate(time.time() + 20, usegmt=True)
        seconds = _parse_retry_after(httpx.Headers({"retry-after": when}))
        assert seconds is not None and 18 <= seconds <= 20

    def test_http_date_in_past_clamps_to_zero(self) -> None:
        when = email.utils.formatdate(time.time() - 3600, usegmt=True)
        assert _parse_retry_after(httpx.Headers({"retry-after": when})) == 0

    def test_http_date_without_timezone_is_read_as_utc(self) -> None:
        future = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=30)
        when = future.strftime("%a, %d %b %Y %H:%M:%S")
        seconds = _parse_retry_after(httpx.Headers({"retry-after": when}))
        assert seconds is not None and 27 <= seconds <= 30

    def test_unparseable_value(self) -> None:
        assert _parse_retry_after(httpx.Headers({"retry-after": "soon"})) is None

    @pytest.mark.xfail(strict=True, reason="generator bug: retry-after-ms compares a str header to 0 and is ignored")
    def test_retry_after_ms(self) -> None:
        assert _parse_retry_after(httpx.Headers({"retry-after-ms": "1500"})) == 1.5

    def test_retry_after_ms_currently_falls_back_to_retry_after(self) -> None:
        headers = httpx.Headers({"retry-after-ms": "1500", "retry-after": "4"})
        assert _parse_retry_after(headers) == 4.0

    def test_retry_timeout_uses_header_when_reasonable(self) -> None:
        response = httpx.Response(429, headers={"retry-after": "30"})
        assert _retry_timeout(response, retries=0) == 30.0

    def test_retry_timeout_jitter_window(self) -> None:
        response = httpx.Response(503)
        for retries in range(6):
            low, high = _backoff_bounds(retries)
            assert low <= _retry_timeout(response, retries=retries) <= high


class TestRequestOptions:
    def test_additional_headers_and_query_parameters(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_json(200, USAGE_OK)
        client.info.get_usage(
            from_=dt.date(2024, 2, 1),
            request_options={
                "additional_headers": {"X-Request-Id": "req-42"},
                "additional_query_parameters": {"debug": "1"},
            },
        )
        sent = api.last
        assert sent.headers["x-request-id"] == "req-42"
        assert sorted(sent.query) == [("debug", "1"), ("from", "2024-02-01")]
        # Caller headers are added to, not instead of, the SDK's own.
        assert sent.headers["authorization"] == f"Bearer {TEST_TOKEN}"

    def test_additional_headers_can_override_sdk_headers(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_json(200, USAGE_OK)
        client.info.get_usage(request_options={"additional_headers": {"Authorization": "Bearer other"}})
        assert api.last.headers["authorization"] == "Bearer other"

    def test_additional_body_parameters_merge_into_json(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_json(200, minimal_instance(EntitySearchResponse))
        client.search.search_entity(q="ACME", request_options={"additional_body_parameters": {"geo_facets": True}})
        assert api.last.json() == {"q": "ACME", "geo_facets": True}

    def test_additional_body_parameters_on_bodiless_request(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_json(200, USAGE_OK)
        client.info.get_usage(request_options={"additional_body_parameters": {"trace": True}})
        assert api.last.json() == {"trace": True}

    def test_per_request_timeout_overrides_client_timeout(self, api: FakeApi) -> None:
        client = BaseClient(
            base_url=BASE_URL,
            client_id="i",
            client_secret="s",
            timeout=7,
            httpx_client=api.sync_client(),
            _token_getter_override=lambda: TEST_TOKEN,
        )
        api.queue_json(200, USAGE_OK)
        client.info.get_usage()
        client.info.get_usage(request_options={"timeout_in_seconds": 2})
        assert api.requests[0].timeout["read"] == 7
        assert api.requests[1].timeout["read"] == 2

    @pytest.mark.xfail(strict=True, reason="generator bug: a custom httpx client's timeout is replaced by None")
    def test_custom_httpx_client_timeout_is_kept(self, api: FakeApi) -> None:
        client = BaseClient(
            base_url=BASE_URL,
            client_id="i",
            client_secret="s",
            httpx_client=httpx.Client(transport=api.transport, timeout=5),
            _token_getter_override=lambda: TEST_TOKEN,
        )
        api.queue_json(200, USAGE_OK)
        client.info.get_usage()
        assert api.last.timeout["read"] == 5

    def test_base_url_trailing_slash_is_tolerated(self, api: FakeApi) -> None:
        client = BaseClient(
            base_url=BASE_URL + "/",
            client_id="i",
            client_secret="s",
            httpx_client=api.sync_client(),
            _token_getter_override=lambda: TEST_TOKEN,
        )
        api.queue_json(200, USAGE_OK)
        client.info.get_usage()
        assert str(api.last.url) == f"{BASE_URL}/v1/usage"

    def test_successful_response_that_is_not_json_raises_api_error(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_text(200, "OK")
        with pytest.raises(ApiError) as excinfo:
            client.info.get_usage()
        err = raised(excinfo, ApiError)
        assert err.status_code == 200
        assert err.body == "OK"

    def test_api_error_str_includes_status_and_body(self) -> None:
        assert str(ApiError(status_code=503, body={"m": 1})) == "status_code: 503, body: {'m': 1}"
