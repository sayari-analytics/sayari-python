"""Shared helpers for the mocked SDK tests: a recording fake API and the error-body catalogue.

Everything here runs against ``httpx.MockTransport``. No test in this package talks to a real server; the
package conftest blocks the real httpx transports so a missed mock fails loudly instead of reaching the
network.
"""

import json
import typing
import urllib.parse

import httpx
import pytest

from sayari.core.api_error import ApiError
from sayari.shared_errors.errors.bad_gateway import BadGateway
from sayari.shared_errors.errors.bad_request import BadRequest
from sayari.shared_errors.errors.connection_error import ConnectionError as SayariConnectionError
from sayari.shared_errors.errors.internal_server_error import InternalServerError
from sayari.shared_errors.errors.method_not_allowed import MethodNotAllowed
from sayari.shared_errors.errors.not_acceptable import NotAcceptable
from sayari.shared_errors.errors.not_found import NotFound
from sayari.shared_errors.errors.rate_limit_exceeded import RateLimitExceeded
from sayari.shared_errors.errors.unauthorized import Unauthorized
from sayari.shared_errors.errors.unprocessable_content import UnprocessableContent
from sayari.shared_errors.types.method_not_allowed_response import MethodNotAllowedResponse
from sayari.shared_errors.types.not_acceptable_response import NotAcceptableResponse
from sayari.shared_errors.types.not_found_response import NotFoundResponse
from sayari.shared_errors.types.unprocessable_content_response import UnprocessableContentResponse

BASE_URL = "https://api.test.sayari.invalid"
TEST_TOKEN = "test-access-token"


_RaisedT = typing.TypeVar("_RaisedT", bound=BaseException)


def raised(excinfo: "pytest.ExceptionInfo[typing.Any]", kind: typing.Type[_RaisedT]) -> _RaisedT:
    """Return the exception captured by ``pytest.raises`` typed as ``kind``, failing if it is anything else.

    ``ExceptionInfo.value`` is typed through a TypeVar default that the pinned mypy cannot resolve, so attribute
    access on it does not type-check. This narrows it explicitly instead of silencing the checker.
    """
    value = excinfo.value
    assert isinstance(value, kind), f"expected {kind.__name__}, got {type(value).__name__}: {value!r}"
    return value


class ErrorCase(typing.NamedTuple):
    error_class: typing.Type[ApiError]
    # The Pydantic model the error body is parsed into, or None where the API definition types the body as
    # ``Optional[Any]`` and the SDK passes the decoded JSON through unchanged.
    body_model: typing.Optional[typing.Type[typing.Any]]
    body: typing.Dict[str, typing.Any]


def _std_error(status: int, message: str) -> typing.Dict[str, typing.Any]:
    return {"status": status, "message": [message], "success": False}


# The typed error each documented status maps to, with a body shaped like the API's error responses.
ERROR_CASES: typing.Dict[int, ErrorCase] = {
    400: ErrorCase(BadRequest, None, _std_error(400, "invalid query parameter")),
    401: ErrorCase(Unauthorized, None, _std_error(401, "token expired")),
    404: ErrorCase(NotFound, NotFoundResponse, _std_error(404, "entity not found")),
    405: ErrorCase(MethodNotAllowed, MethodNotAllowedResponse, _std_error(405, "method not allowed")),
    406: ErrorCase(NotAcceptable, NotAcceptableResponse, _std_error(406, "not acceptable")),
    422: ErrorCase(UnprocessableContent, UnprocessableContentResponse, _std_error(422, "unprocessable content")),
    429: ErrorCase(RateLimitExceeded, None, _std_error(429, "rate limit exceeded")),
    500: ErrorCase(InternalServerError, None, _std_error(500, "internal error")),
    502: ErrorCase(BadGateway, None, _std_error(502, "bad gateway")),
    520: ErrorCase(SayariConnectionError, None, _std_error(520, "connection error")),
}

ALL_DOCUMENTED_STATUSES = sorted(ERROR_CASES)


class RecordedRequest(typing.NamedTuple):
    method: str
    url: httpx.URL
    headers: httpx.Headers
    body: bytes
    timeout: typing.Dict[str, typing.Optional[float]]

    @property
    def path(self) -> str:
        return self.url.path

    @property
    def raw_path(self) -> str:
        """The path exactly as it went on the wire, before percent-decoding."""
        return self.url.raw_path.decode("ascii").split("?", 1)[0]

    @property
    def query(self) -> typing.List[typing.Tuple[str, str]]:
        return urllib.parse.parse_qsl(self.url.query.decode("ascii"), keep_blank_values=True)

    def json(self) -> typing.Any:
        return json.loads(self.body) if self.body else None


Responder = typing.Callable[[httpx.Request], httpx.Response]


class FakeApi:
    """A scripted HTTP server. Queue responses, then inspect what the SDK sent.

    Responses are served in order. When only one is left it is reused, so a test that expects retries
    can queue a single failing response. If nothing was queued the request fails the test.
    """

    def __init__(self) -> None:
        self.requests: typing.List[RecordedRequest] = []
        self._responses: typing.List[typing.Union[httpx.Response, Responder]] = []

    def queue(self, response: typing.Union[httpx.Response, Responder]) -> "FakeApi":
        self._responses.append(response)
        return self

    def queue_json(self, status_code: int, body: typing.Any, headers: typing.Optional[dict] = None) -> "FakeApi":
        return self.queue(httpx.Response(status_code, json=body, headers=headers))

    def queue_text(self, status_code: int, text: str, headers: typing.Optional[dict] = None) -> "FakeApi":
        return self.queue(httpx.Response(status_code, text=text, headers=headers))

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(
            RecordedRequest(
                method=request.method,
                url=request.url,
                headers=request.headers,
                body=request.read(),
                timeout=request.extensions.get("timeout", {}),
            )
        )
        if not self._responses:
            raise AssertionError(f"FakeApi got an unexpected request: {request.method} {request.url}")
        response = self._responses[0] if len(self._responses) == 1 else self._responses.pop(0)
        if callable(response):
            return response(request)
        return httpx.Response(response.status_code, headers=response.headers, content=response.content, request=request)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def sync_client(self) -> httpx.Client:
        return httpx.Client(transport=self.transport)

    def async_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport)

    @property
    def last(self) -> RecordedRequest:
        assert self.requests, "no request was sent"
        return self.requests[-1]
