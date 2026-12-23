"""Generated ``sayari.core`` helpers: JSON encoding, datetime serialisation, wire aliases, files and streaming."""

import dataclasses
import datetime as dt
import decimal
import enum
import pathlib
import typing

import httpx
import pytest

from sayari.core.datetime_utils import serialize_datetime
from sayari.core.file import convert_file_dict_to_httpx_tuples, with_content_type
from sayari.core.http_client import AsyncHttpClient, HttpClient
from sayari.core.jsonable_encoder import jsonable_encoder
from sayari.core.pydantic_utilities import parse_obj_as
from sayari.project_entity.types.risk_change_filters import RiskChangeFilters
from sayari.trade.types.supplier_metadata import SupplierMetadata

from .support import BASE_URL, FakeApi

UTC = dt.timezone.utc
PLUS_FIVE = dt.timezone(dt.timedelta(hours=5))


class Colour(enum.Enum):
    RED = "red"


@dataclasses.dataclass
class Point:
    x: int
    when: dt.date


class Mapping:
    """Not JSON-native, but convertible with dict()."""

    def keys(self) -> typing.List[str]:
        return ["a"]

    def __getitem__(self, key: str) -> int:
        return 1


class PlainObject:
    def __init__(self) -> None:
        self.name = "obj"


class TestSerializeDatetime:
    def test_utc_uses_z_suffix(self) -> None:
        assert serialize_datetime(dt.datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)) == "2024-01-02T03:04:05Z"

    def test_offset_is_kept(self) -> None:
        assert serialize_datetime(dt.datetime(2024, 1, 2, 3, 4, 5, tzinfo=PLUS_FIVE)) == "2024-01-02T03:04:05+05:00"

    def test_naive_datetime_gets_local_offset(self) -> None:
        naive = dt.datetime(2024, 1, 2, 3, 4, 5)
        local = naive.replace(tzinfo=dt.datetime.now().astimezone().tzinfo)
        expected = local.isoformat().replace("+00:00", "Z")
        assert serialize_datetime(naive) == expected


class TestJsonableEncoder:
    def test_scalars_and_containers(self) -> None:
        value = {
            "s": "x",
            "i": 1,
            "f": 1.5,
            "n": None,
            "date": dt.date(2024, 2, 29),
            "dt": dt.datetime(2024, 2, 29, 23, 59, tzinfo=UTC),
            "enum": Colour.RED,
            "path": pathlib.PurePosixPath("/tmp/a.csv"),
            "bytes": b"\x00\xff",
            "tuple": (1, 2),
            "set": {3},
            "frozen": frozenset({4}),
            "gen": (i for i in range(2)),
        }
        assert jsonable_encoder(value) == {
            "s": "x",
            "i": 1,
            "f": 1.5,
            "n": None,
            "date": "2024-02-29",
            "dt": "2024-02-29T23:59:00Z",
            "enum": "red",
            "path": "/tmp/a.csv",
            "bytes": "AP8=",
            "tuple": [1, 2],
            "set": [3],
            "frozen": [4],
            "gen": [0, 1],
        }

    def test_dataclass(self) -> None:
        assert jsonable_encoder(Point(x=1, when=dt.date(2020, 5, 6))) == {"x": 1, "when": "2020-05-06"}

    def test_pydantic_model_uses_wire_aliases_and_drops_unset(self) -> None:
        model = RiskChangeFilters(from_="2024-01-01", risk_factor=["sanctioned"])
        assert jsonable_encoder(model) == {"from": "2024-01-01", "risk_factor": ["sanctioned"]}

    def test_custom_encoder_exact_type_and_subclass(self) -> None:
        class Special(str):
            pass

        assert jsonable_encoder(Special("v"), custom_encoder={Special: lambda o: "exact"}) == "exact"
        assert jsonable_encoder(Special("v"), custom_encoder={str: lambda o: "by-isinstance"}) == "by-isinstance"

    def test_custom_encoder_applies_inside_models(self) -> None:
        model = RiskChangeFilters(to="2024-12-31")
        assert jsonable_encoder(model, custom_encoder={str: lambda s: s.upper()}) == {"TO": "2024-12-31".upper()}

    def test_fallbacks_for_mapping_and_plain_objects(self) -> None:
        assert jsonable_encoder(Mapping()) == {"a": 1}
        assert jsonable_encoder(PlainObject()) == {"name": "obj"}

    def test_decimal_is_encoded_as_exact_string(self) -> None:
        # Falls through to pydantic's encoder, which keeps full precision as a string.
        assert jsonable_encoder(decimal.Decimal("1.50")) == "1.50"

    def test_unencodable_object_raises(self) -> None:
        with pytest.raises(ValueError):
            jsonable_encoder(object())


class TestWireAliases:
    def test_response_aliases_are_read_into_python_names(self) -> None:
        wire = {"latestShipmentDate": "2024-03-01", "shipments": 4, "hsCodes": []}
        parsed = parse_obj_as(SupplierMetadata, wire)
        assert parsed.latest_shipment_date == "2024-03-01"
        assert parsed.shipments == 4
        assert parsed.dict() == wire

    def test_json_drops_unset_fields(self) -> None:
        assert RiskChangeFilters(to="2024-01-01").json() == '{"to":"2024-01-01"}'

    @pytest.mark.xfail(
        strict=True, reason="generator quirk: .json() ignores FieldMetadata wire aliases; .dict() honours them"
    )
    def test_json_uses_wire_aliases(self) -> None:
        assert RiskChangeFilters(from_="2024-01-01").json() == '{"from":"2024-01-01"}'

    def test_dict_keeps_explicit_none_but_drops_unset(self) -> None:
        model = RiskChangeFilters(to=None, risk_category=["sanctions"])
        assert model.dict() == {"to": None, "risk_category": ["sanctions"]}

    def test_model_construct_accepts_wire_names(self) -> None:
        # "from" is a Python keyword, so the wire name can only arrive through an untyped mapping.
        wire_fields: typing.Dict[str, typing.Any] = {"from": "2024-06-01"}
        model = RiskChangeFilters.model_construct(**wire_fields)
        assert model.from_ == "2024-06-01"


class TestFiles:
    def test_convert_file_dict_expands_lists(self) -> None:
        assert convert_file_dict_to_httpx_tuples({"a": b"1", "b": [b"2", b"3"]}) == [
            ("a", b"1"),
            ("b", b"2"),
            ("b", b"3"),
        ]

    @pytest.mark.parametrize(
        "file,expected",
        [
            (b"raw", (None, b"raw", "text/csv")),
            (("a.csv", b"x"), ("a.csv", b"x", "text/csv")),
            (("a.csv", b"x", None), ("a.csv", b"x", "text/csv")),
            (("a.csv", b"x", "application/json"), ("a.csv", b"x", "application/json")),
            (("a.csv", b"x", None, {"X-H": "1"}), ("a.csv", b"x", "text/csv", {"X-H": "1"})),
        ],
    )
    def test_with_content_type(self, file: typing.Any, expected: typing.Any) -> None:
        assert with_content_type(file=file, default_content_type="text/csv") == expected

    def test_with_content_type_rejects_bad_tuple(self) -> None:
        with pytest.raises(ValueError, match="Unexpected tuple length: 5"):
            with_content_type(file=("a", b"x", None, {}, "extra"), default_content_type="text/csv")  # type: ignore


def _base_url_supplier(base_url: typing.Optional[str]) -> typing.Optional[typing.Callable[[], str]]:
    if base_url is None:
        return None
    url = base_url
    return lambda: url


def http_client(api: FakeApi, base_url: typing.Optional[str] = BASE_URL) -> HttpClient:
    return HttpClient(
        httpx_client=api.sync_client(),
        base_timeout=lambda: 10,
        base_headers=lambda: {"X-Base": "1"},
        base_url=_base_url_supplier(base_url),
    )


def async_http_client(api: FakeApi, base_url: typing.Optional[str] = BASE_URL) -> AsyncHttpClient:
    return AsyncHttpClient(
        httpx_client=api.async_client(),
        base_timeout=lambda: 10,
        base_headers=lambda: {"X-Base": "1"},
        base_url=_base_url_supplier(base_url),
    )


class TestHttpClient:
    def test_missing_base_url_is_rejected(self, api: FakeApi) -> None:
        with pytest.raises(ValueError, match="base_url is required"):
            http_client(api, base_url=None).request("v1/usage", method="GET")
        assert api.requests == []

    async def test_async_missing_base_url_is_rejected(self, api: FakeApi) -> None:
        with pytest.raises(ValueError, match="base_url is required"):
            await async_http_client(api, base_url=None).request("v1/usage", method="GET")

    def test_explicit_base_url_overrides_default(self, api: FakeApi) -> None:
        api.queue_json(200, {})
        http_client(api).request("v1/usage", method="GET", base_url="https://other.invalid")
        assert str(api.last.url) == "https://other.invalid/v1/usage"

    def test_multipart_files_and_form_data(self, api: FakeApi) -> None:
        api.queue_json(200, {})
        http_client(api).request(
            "v1/upload",
            method="POST",
            data={"project": "p1"},
            files={"file": ("rows.csv", b"name\nACME\n", "text/csv"), "skip": None},
        )
        sent = api.last
        assert sent.headers["content-type"].startswith("multipart/form-data")
        assert b'name="project"' in sent.body and b"p1" in sent.body
        assert b'filename="rows.csv"' in sent.body and b"ACME" in sent.body
        assert b'name="skip"' not in sent.body

    @pytest.mark.xfail(strict=True, reason="generator bug: the recursive retry call drops data=, losing form bodies")
    def test_form_body_survives_a_retry(self, api: FakeApi, sleeps: typing.List[float]) -> None:
        api.queue_json(503, {}).queue_json(200, {})
        http_client(api).request("v1/upload", method="POST", data={"project": "p1"}, request_options={"max_retries": 3})
        assert api.requests[1].body == api.requests[0].body

    def test_stream_yields_response_body(self, api: FakeApi) -> None:
        api.queue(httpx.Response(200, content=b"chunk-1chunk-2"))
        with http_client(api).stream(
            "v1/export",
            method="GET",
            params={"page": 2},
            request_options={"additional_headers": {"X-Extra": "y"}, "additional_query_parameters": {"q": "z"}},
        ) as response:
            assert b"".join(response.iter_bytes()) == b"chunk-1chunk-2"
        sent = api.last
        assert sorted(sent.query) == [("page", "2"), ("q", "z")]
        assert sent.headers["x-base"] == "1" and sent.headers["x-extra"] == "y"
        assert sent.timeout["read"] == 10

    def test_stream_with_files(self, api: FakeApi) -> None:
        api.queue(httpx.Response(200, content=b"ok"))
        with http_client(api).stream(
            "v1/upload", method="POST", files={"file": ("a.txt", b"hello")}, request_options={"timeout_in_seconds": 3}
        ) as response:
            assert response.read() == b"ok"
        assert b"hello" in api.last.body
        assert api.last.timeout["read"] == 3

    async def test_async_stream(self, api: FakeApi) -> None:
        api.queue(httpx.Response(200, content=b"async-bytes"))
        async with async_http_client(api).stream(
            "v1/export",
            method="GET",
            files={"file": ("a.txt", b"up")},
            request_options={"timeout_in_seconds": 4, "additional_headers": {"X-A": "1"}},
        ) as response:
            body = b"".join([chunk async for chunk in response.aiter_bytes()])
        assert body == b"async-bytes"
        assert api.last.headers["x-a"] == "1"
        assert api.last.timeout["read"] == 4

    async def test_async_multipart_request(self, api: FakeApi) -> None:
        api.queue_json(200, {})
        await async_http_client(api).request(
            "v1/upload",
            method="POST",
            data={"k": "v"},
            files={"file": [("a.txt", b"1"), ("b.txt", b"2")]},
        )
        assert b'filename="a.txt"' in api.last.body and b'filename="b.txt"' in api.last.body


class TestNetworkGuard:
    """The package conftest must stop any request that is not mocked, so no test can reach a real server."""

    def test_sync_request_is_blocked(self) -> None:
        from .conftest import NetworkBlocked

        with pytest.raises(NetworkBlocked):
            httpx.Client().get("https://api.sayari.com/v1/usage")

    async def test_async_request_is_blocked(self) -> None:
        from .conftest import NetworkBlocked

        async with httpx.AsyncClient() as client:
            with pytest.raises(NetworkBlocked):
                await client.get("https://api.sayari.com/v1/usage")
