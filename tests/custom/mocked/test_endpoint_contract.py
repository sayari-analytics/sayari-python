import json
import typing

import pydantic
import pytest

from sayari.base_client import AsyncBaseClient, BaseClient
from sayari.client import encode_record_id
from sayari.core.api_error import ApiError
from sayari.record.types.get_record_response import GetRecordResponse

from .endpoints import ENDPOINTS, Endpoint
from .schema_payloads import minimal_instance
from .support import ALL_DOCUMENTED_STATUSES, ERROR_CASES, TEST_TOKEN, FakeApi, raised

ENDPOINT_PARAMS = [pytest.param(e, id=e.id) for e in ENDPOINTS]
PROXY_HTML_ERROR_PAGE = "<html>upstream timeout</html>"


def _sync_call(client: BaseClient, endpoint: Endpoint) -> typing.Any:
    return getattr(getattr(client, endpoint.resource), endpoint.method)(*endpoint.args, **endpoint.kwargs)


async def _async_call(client: AsyncBaseClient, endpoint: Endpoint) -> typing.Any:
    return await getattr(getattr(client, endpoint.resource), endpoint.method)(*endpoint.args, **endpoint.kwargs)


def _return_type(client: typing.Any, endpoint: Endpoint) -> typing.Any:
    method = getattr(getattr(client, endpoint.resource), endpoint.method)
    return typing.get_type_hints(method)["return"]


def _queue_success(api: FakeApi, return_type: typing.Any) -> typing.Any:
    if return_type is type(None):
        api.queue_text(204, "")
        return None
    payload = minimal_instance(return_type)
    api.queue_json(200, payload)
    return payload


def _assert_request(api: FakeApi, endpoint: Endpoint) -> None:
    assert len(api.requests) == 1, "exactly one request should be sent"
    sent = api.last
    assert sent.method == endpoint.http_method
    assert sent.path == endpoint.path
    assert sorted(sent.query) == sorted(endpoint.query)
    assert sent.json() == endpoint.json
    assert sent.headers["authorization"] == f"Bearer {TEST_TOKEN}"
    assert sent.headers["x-fern-language"] == "Python"
    assert sent.headers["x-fern-sdk-name"] == "sayari"
    if endpoint.json is not None:
        assert sent.headers["content-type"] == "application/json"


def _assert_success_result(result: typing.Any, return_type: typing.Any, payload: typing.Any) -> None:
    if return_type is type(None):
        assert result is None
        return
    assert isinstance(result, typing.get_origin(return_type) or return_type)
    assert _serialised_back_to_wire(result, return_type) == payload


def _serialised_back_to_wire(result: typing.Any, return_type: typing.Any) -> typing.Any:
    adapter = pydantic.TypeAdapter(return_type)
    return json.loads(adapter.dump_json(result, by_alias=True, exclude_unset=True))


def _assert_error(excinfo: "pytest.ExceptionInfo[typing.Any]", endpoint: Endpoint, status: int) -> None:
    case = ERROR_CASES[status]
    err = raised(excinfo, ApiError)
    assert err.status_code == status
    documented_for_endpoint = status in endpoint.statuses
    if not documented_for_endpoint:
        assert type(err) is ApiError
        assert err.body == case.body
        return
    assert type(err) is case.error_class
    if case.body_model is None:
        assert err.body == case.body
    else:
        assert isinstance(err.body, case.body_model)
        assert err.body.status == status
        assert err.body.message == case.body["message"]
        assert err.body.success is False


class TestSyncEndpoints:
    @pytest.mark.parametrize("endpoint", ENDPOINT_PARAMS)
    def test_request_shape_and_success(self, api: FakeApi, client: BaseClient, endpoint: Endpoint) -> None:
        return_type = _return_type(client, endpoint)
        payload = _queue_success(api, return_type)
        result = _sync_call(client, endpoint)
        _assert_request(api, endpoint)
        _assert_success_result(result, return_type, payload)

    @pytest.mark.parametrize("status", ALL_DOCUMENTED_STATUSES)
    @pytest.mark.parametrize("endpoint", ENDPOINT_PARAMS)
    def test_error_status_mapping(self, api: FakeApi, client: BaseClient, endpoint: Endpoint, status: int) -> None:
        api.queue_json(status, ERROR_CASES[status].body)
        with pytest.raises(ApiError) as excinfo:
            _sync_call(client, endpoint)
        _assert_error(excinfo, endpoint, status)

    @pytest.mark.parametrize("endpoint", ENDPOINT_PARAMS)
    def test_unmapped_status_raises_api_error_with_json_body(
        self, api: FakeApi, client: BaseClient, endpoint: Endpoint
    ) -> None:
        body = {"detail": "I'm a teapot"}
        api.queue_json(418, body)
        with pytest.raises(ApiError) as excinfo:
            _sync_call(client, endpoint)
        err = raised(excinfo, ApiError)
        assert type(err) is ApiError
        assert err.status_code == 418
        assert err.body == body

    @pytest.mark.parametrize("endpoint", ENDPOINT_PARAMS)
    def test_non_json_error_body_raises_api_error_with_text(
        self, api: FakeApi, client: BaseClient, endpoint: Endpoint
    ) -> None:
        api.queue_text(500, PROXY_HTML_ERROR_PAGE, headers={"content-type": "text/html"})
        with pytest.raises(ApiError) as excinfo:
            _sync_call(client, endpoint)
        err = raised(excinfo, ApiError)
        assert type(err) is ApiError
        assert err.status_code == 500
        assert err.body == PROXY_HTML_ERROR_PAGE


class TestAsyncEndpoints:
    @pytest.mark.parametrize("endpoint", ENDPOINT_PARAMS)
    async def test_request_shape_and_success(
        self, api: FakeApi, async_client: AsyncBaseClient, endpoint: Endpoint
    ) -> None:
        return_type = _return_type(async_client, endpoint)
        payload = _queue_success(api, return_type)
        result = await _async_call(async_client, endpoint)
        _assert_request(api, endpoint)
        _assert_success_result(result, return_type, payload)

    @pytest.mark.parametrize("status", ALL_DOCUMENTED_STATUSES)
    @pytest.mark.parametrize("endpoint", ENDPOINT_PARAMS)
    async def test_error_status_mapping(
        self, api: FakeApi, async_client: AsyncBaseClient, endpoint: Endpoint, status: int
    ) -> None:
        api.queue_json(status, ERROR_CASES[status].body)
        with pytest.raises(ApiError) as excinfo:
            await _async_call(async_client, endpoint)
        _assert_error(excinfo, endpoint, status)

    @pytest.mark.parametrize("endpoint", ENDPOINT_PARAMS)
    async def test_unmapped_status_raises_api_error_with_json_body(
        self, api: FakeApi, async_client: AsyncBaseClient, endpoint: Endpoint
    ) -> None:
        body = {"detail": "I'm a teapot"}
        api.queue_json(418, body)
        with pytest.raises(ApiError) as excinfo:
            await _async_call(async_client, endpoint)
        err = raised(excinfo, ApiError)
        assert type(err) is ApiError
        assert err.status_code == 418
        assert err.body == body

    @pytest.mark.parametrize("endpoint", ENDPOINT_PARAMS)
    async def test_non_json_error_body_raises_api_error_with_text(
        self, api: FakeApi, async_client: AsyncBaseClient, endpoint: Endpoint
    ) -> None:
        api.queue_text(500, PROXY_HTML_ERROR_PAGE, headers={"content-type": "text/html"})
        with pytest.raises(ApiError) as excinfo:
            await _async_call(async_client, endpoint)
        err = raised(excinfo, ApiError)
        assert type(err) is ApiError
        assert err.status_code == 500
        assert err.body == PROXY_HTML_ERROR_PAGE


def test_endpoint_table_covers_every_public_api_method(client: BaseClient, async_client: AsyncBaseClient) -> None:
    covered = {(e.resource, e.method) for e in ENDPOINTS}
    assert len(covered) == len(ENDPOINTS), "duplicate endpoint entries"
    for sdk in (client, async_client):
        public = set()
        for resource, sub_client in vars(sdk).items():
            if resource.startswith("_"):
                continue
            for name in dir(sub_client):
                if not name.startswith("_") and callable(getattr(sub_client, name)):
                    public.add((resource, name))
        assert public == covered


class TestPathParameters:
    def test_pre_encoded_record_id_reaches_the_wire_intact(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_json(200, minimal_instance(GetRecordResponse))
        client.record.get_record(encode_record_id("src/rec 1"))
        assert api.last.undecoded_path == "/v1/record/src%2Frec%201"

    @pytest.mark.xfail(strict=True, reason="generator bug: path parameters are interpolated without percent-encoding")
    def test_raw_record_id_with_slash_is_encoded_by_the_sdk(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_json(200, minimal_instance(GetRecordResponse))
        client.record.get_record("src/rec")
        assert api.last.undecoded_path == "/v1/record/src%2Frec"


class TestMalformedErrorBodies:
    @pytest.mark.xfail(
        strict=True, reason="generator behaviour: a typed error body that fails validation leaks pydantic errors"
    )
    def test_malformed_404_body_still_raises_an_api_error(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_json(404, {"error": "not here"})
        with pytest.raises(ApiError):
            client.entity.get_entity("ent_1")

    def test_malformed_404_body_currently_raises_validation_error(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_json(404, {"error": "not here"})
        with pytest.raises(pydantic.ValidationError):
            client.entity.get_entity("ent_1")

    def test_malformed_untyped_error_body_passes_through(self, api: FakeApi, client: BaseClient) -> None:
        api.queue_json(400, ["unexpected", "shape"])
        with pytest.raises(ApiError) as excinfo:
            client.entity.get_entity("ent_1")
        err = raised(excinfo, ApiError)
        assert err.body == ["unexpected", "shape"]
