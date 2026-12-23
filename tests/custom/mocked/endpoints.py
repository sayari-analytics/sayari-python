# Regression pin of SDK 0.1.44's wire contract, not an independent spec; update entries only for intended changes.

import datetime as dt
import typing

from sayari.attributes.types.add_attribute import AddAttribute
from sayari.attributes.types.update_attribute import UpdateAttribute
from sayari.project.types.create_project_request import CreateProjectRequest
from sayari.project_entity.types.create_resolved_project_entity_request import CreateResolvedProjectEntityRequest
from sayari.project_entity.types.project_entities_filter import ProjectEntitiesFilter
from sayari.project_entity.types.project_entity_risk_summary_filters import ProjectEntityRiskSummaryFilters
from sayari.project_entity.types.resolution_attributes import ResolutionAttributes
from sayari.project_entity.types.save_project_entity_body import SaveProjectEntityBody
from sayari.project_entity.types.update_project_entity_matches_body import UpdateProjectEntityMatchesBody
from sayari.project_entity_attributes.types.create_project_entity_attribute_request import (
    CreateProjectEntityAttributeRequest,
)
from sayari.project_entity_attributes.types.update_project_entity_attribute_request import (
    UpdateProjectEntityAttributeRequest,
)
from sayari.project_entity_supply_chain_snapshots.types.create_project_entity_supply_chain_snapshot_request import (
    CreateProjectEntitySupplyChainSnapshotRequest,
)
from sayari.resolution.types.resolution_body import ResolutionBody
from sayari.resolution.types.resolution_upload_body import ResolutionUploadBody
from sayari.resource.types.save_entity_request import SaveEntityRequest
from sayari.search.types.filter_list import FilterList
from sayari.trade.types.trade_filter_list import TradeFilterList

Query = typing.List[typing.Tuple[str, str]]

STANDARD_STATUSES = (400, 401, 404, 405, 429, 500)
STANDARD_AND_GATEWAY_STATUSES = (400, 401, 404, 405, 429, 500, 502, 520)
SEARCH_STATUSES = (400, 401, 405, 406, 429, 500)

PROJECT_ID = "proj_1"
PROJECT_ENTITY_ID = "pe_2"
PROJECT_ENTITY_PATH = f"/v1/projects/{PROJECT_ID}/entities/{PROJECT_ENTITY_ID}"


class Endpoint(typing.NamedTuple):
    resource: str
    method: str
    args: typing.Tuple[typing.Any, ...]
    kwargs: typing.Dict[str, typing.Any]
    http_method: str
    path: str
    query: Query
    json: typing.Any
    statuses: typing.Tuple[int, ...]

    @property
    def id(self) -> str:
        return f"{self.resource}.{self.method}"


def ep(
    resource: str,
    method: str,
    http_method: str,
    path: str,
    *args: typing.Any,
    statuses: typing.Tuple[int, ...] = STANDARD_STATUSES,
    query: typing.Optional[Query] = None,
    json: typing.Any = None,
    **kwargs: typing.Any,
) -> Endpoint:
    return Endpoint(resource, method, args, kwargs, http_method, path, query or [], json, statuses)


# One entry per line group reads as a table; keep the formatter from exploding it.
# fmt: off
ENDPOINTS: typing.List[Endpoint] = [
    ep(
        "attributes", "post_attribute", "POST", "/v1/attribute",
        request=AddAttribute(entity="ent_1", type="name", value={"value": "ACME"}),
        json={"entity": "ent_1", "type": "name", "value": {"value": "ACME"}},
        statuses=(400, 401, 405, 429, 500, 502, 520),
    ),
    ep(
        "attributes", "patch_attribute", "PATCH", "/v1/attribute/attr_1", "attr_1",
        request=UpdateAttribute(value={"value": "ACME Ltd"}, from_date="2020-01-01"),
        json={"value": {"value": "ACME Ltd"}, "from_date": "2020-01-01"},
        statuses=STANDARD_AND_GATEWAY_STATUSES,
    ),
    ep(
        "attributes", "delete_attribute", "DELETE", "/v1/attribute/attr_1", "attr_1",
        statuses=STANDARD_AND_GATEWAY_STATUSES,
    ),
    ep(
        "auth", "get_token", "POST", "/oauth/token",
        client_id="cid", client_secret="secret",
        json={"client_id": "cid", "client_secret": "secret", "audience": "sayari.com",
              "grant_type": "client_credentials"},
        statuses=(400, 401, 500),
    ),
    ep(
        "entity", "get_entity", "GET", "/v1/entity/ent_1", "ent_1",
        relationships_limit=5, relationships_type="shareholder_of", relationships_start_date=dt.date(2020, 1, 2),
        attributes_name_limit=3, possibly_same_as_next="tok",
        query=[("attributes.name.limit", "3"), ("relationships.limit", "5"),
               ("relationships.type", "shareholder_of"), ("relationships.startDate", "2020-01-02"),
               ("possibly_same_as.next", "tok")],
    ),
    ep("entity", "entity_summary", "GET", "/v1/entity_summary/ent_1", "ent_1"),
    ep(
        "info", "get_usage", "GET", "/v1/usage",
        from_=dt.date(2024, 1, 1), to=dt.date(2024, 1, 31),
        query=[("from", "2024-01-01"), ("to", "2024-01-31")],
        statuses=(400, 401, 404, 429, 500),
    ),
    ep(
        "info", "get_history", "GET", "/v1/history",
        events=["/v1/entity", "/v1/search/entity"], size=10, token="next-page",
        query=[("events", "/v1/entity"), ("events", "/v1/search/entity"), ("size", "10"), ("token", "next-page")],
        statuses=(400, 401, 404, 429, 500),
    ),
    ep("metadata", "metadata", "GET", "/metadata", statuses=(400, 401, 429, 500)),
    ep(
        "negative_news", "negative_news", "GET", "/v1/negative_news",
        name="ACME", topic="cyber", until=dt.date(2024, 6, 30),
        query=[("name", "ACME"), ("topic", "cyber"), ("until", "2024-06-30")],
        statuses=(400, 401, 404, 429, 500),
    ),
    ep(
        "notifications", "project_notifications", "GET", f"/v1/notifications/projects/{PROJECT_ID}", PROJECT_ID,
        limit=20, offset=40, sort="-date",
        query=[("limit", "20"), ("offset", "40"), ("sort", "-date")],
        statuses=STANDARD_AND_GATEWAY_STATUSES,
    ),
    ep(
        "notifications", "resource_notifications", "GET", "/v1/notifications/resources/res_1", "res_1",
        limit=5, query=[("limit", "5")], statuses=STANDARD_AND_GATEWAY_STATUSES,
    ),
    ep(
        "notifications", "delete_project_notifications", "DELETE", f"/v1/notifications/projects/{PROJECT_ID}",
        PROJECT_ID,
    ),
    ep("notifications", "delete_entity_notifications", "DELETE", "/v1/notifications/entity/ent_1", "ent_1"),
    ep("notifications", "delete_resource_notifications", "DELETE", "/v1/notifications/resources/res_1", "res_1"),
    ep("ontology", "get_ontology", "GET", "/v1/ontology"),
    ep("ontology", "get_attributes", "GET", "/v1/ontology/attributes", id=["name", "address"],
       query=[("id", "name"), ("id", "address")]),
    ep("ontology", "get_countries", "GET", "/v1/ontology/countries", id=["USA", "GBR"],
       query=[("id", "USA"), ("id", "GBR")]),
    ep("ontology", "get_currencies", "GET", "/v1/ontology/currencies", id=["USD"], query=[("id", "USD")]),
    ep("ontology", "get_entity_types", "GET", "/v1/ontology/entity_types", id=["company"],
       query=[("id", "company")]),
    ep("ontology", "get_enums", "GET", "/v1/ontology/enums", id=["risk_level"], query=[("id", "risk_level")]),
    ep("ontology", "get_hs_codes", "GET", "/v1/hs_codes", code=["8471", "8542"],
       query=[("code", "8471"), ("code", "8542")]),
    ep("ontology", "get_identifiers", "GET", "/v1/ontology/identifiers", id=["uk_company_number"],
       query=[("id", "uk_company_number")]),
    ep("ontology", "get_languages", "GET", "/v1/ontology/languages", id=["en"], query=[("id", "en")]),
    ep("ontology", "get_regions", "GET", "/v1/ontology/regions", id=["EU"], query=[("id", "EU")]),
    ep("ontology", "get_relationships", "GET", "/v1/ontology/relationships", id=["shareholder_of"],
       query=[("id", "shareholder_of")]),
    ep(
        "ontology", "get_risk_factors", "GET", "/v1/ontology/risk_factors",
        risk_category=["sanctions"], level=["critical", "high"], enabled=True, visible=False,
        query=[("risk_category", "sanctions"), ("level", "critical"), ("level", "high"), ("enabled", "true"),
               ("visible", "false")],
    ),
    ep(
        "ontology", "get_sources", "GET", "/v1/ontology/sources",
        country=["USA"], source_type=["company_registry"],
        query=[("country", "USA"), ("source_type", "company_registry")],
    ),
    ep("ontology", "get_source_types", "GET", "/v1/ontology/source_types", id=["company_registry"],
       query=[("id", "company_registry")]),
    ep("project", "create_project", "POST", "/v1/projects", request=CreateProjectRequest(label="Q3 suppliers"),
       json={"label": "Q3 suppliers"}),
    ep(
        "project", "get_projects", "GET", "/v1/projects",
        limit=25, archived=False, type="supply_chain",
        query=[("limit", "25"), ("archived", "false"), ("type", "supply_chain")],
    ),
    ep("project", "delete_project", "DELETE", f"/v1/projects/{PROJECT_ID}", PROJECT_ID),
    ep(
        "project_entity", "create_project_entity", "POST", f"/v1/projects/{PROJECT_ID}/entities/create", PROJECT_ID,
        request=CreateResolvedProjectEntityRequest(name=["ACME"], country=["USA"]), enable_llm_clean=True,
        query=[("enable_llm_clean", "true")], json={"name": ["ACME"], "country": ["USA"]},
    ),
    ep(
        "project_entity", "get_project_entities", "GET", f"/v1/projects/{PROJECT_ID}/entities", PROJECT_ID,
        limit=10, filter=ProjectEntitiesFilter(risk_category=["sanctions"], country=["USA", "CAN"]),
        query=[("limit", "10"), ("filter[risk_category]", "sanctions"), ("filter[country]", "USA"),
               ("filter[country]", "CAN")],
    ),
    ep("project_entity", "get_project_entity", "GET", PROJECT_ENTITY_PATH, PROJECT_ID, PROJECT_ENTITY_ID),
    ep(
        "project_entity", "add_project_entity_matches", "POST", f"{PROJECT_ENTITY_PATH}/matches",
        PROJECT_ID, PROJECT_ENTITY_ID,
        request=UpdateProjectEntityMatchesBody(entity_ids=["ent_1", "ent_2"]),
        json={"entity_ids": ["ent_1", "ent_2"]},
    ),
    ep(
        "project_entity", "replace_project_entity_matches", "PATCH", f"{PROJECT_ENTITY_PATH}/matches",
        PROJECT_ID, PROJECT_ENTITY_ID,
        request=UpdateProjectEntityMatchesBody(entity_ids=["ent_3"]), json={"entity_ids": ["ent_3"]},
    ),
    ep("project_entity", "delete_project_entity", "DELETE", PROJECT_ENTITY_PATH, PROJECT_ID, PROJECT_ENTITY_ID),
    ep(
        "project_entity", "delete_project_entity_match", "DELETE",
        f"{PROJECT_ENTITY_PATH}/matches/match_9", PROJECT_ID, PROJECT_ENTITY_ID, "match_9",
    ),
    ep(
        "project_entity", "project_entity_exists", "POST", f"/v1/projects/{PROJECT_ID}/entities/exists", PROJECT_ID,
        request=ResolutionAttributes(name=["ACME"], identifier=["12345"]),
        json={"name": ["ACME"], "identifier": ["12345"]},
    ),
    ep(
        "project_entity", "save_project_entity", "POST", f"/v1/projects/{PROJECT_ID}/entities/save", PROJECT_ID,
        request=SaveProjectEntityBody(entity_ids=["ent_1"], attributes=ResolutionAttributes(name=["ACME"]),
                                      profile="corporate"),
        json={"entity_ids": ["ent_1"], "attributes": {"name": ["ACME"]}, "profile": "corporate"},
    ),
    ep(
        "project_entity", "get_project_risk_changes", "GET", f"/v1/projects/{PROJECT_ID}/entities/changes/risk",
        PROJECT_ID,
        limit=50, sort_date="desc", filter_from="2024-01-01", filter_risk_factor=["sanctioned", "pep"],
        query=[("limit", "50"), ("sort.date", "desc"), ("filter.from", "2024-01-01"),
               ("filter.risk_factor", "sanctioned"), ("filter.risk_factor", "pep")],
        statuses=(400, 401, 404, 405, 422, 429, 500),
    ),
    ep(
        "project_entity", "get_project_entity_risk_changes", "GET",
        f"{PROJECT_ENTITY_PATH}/changes/risk", PROJECT_ID, PROJECT_ENTITY_ID,
        filter_to="2024-12-31", filter_risk_category=["sanctions"],
        query=[("filter.to", "2024-12-31"), ("filter.risk_category", "sanctions")],
        statuses=(400, 401, 404, 405, 422, 429, 500),
    ),
    ep(
        "project_entity", "delete_project_risk_changes", "DELETE", f"/v1/projects/{PROJECT_ID}/entities/changes/risk",
        PROJECT_ID,
    ),
    ep(
        "project_entity", "delete_project_entity_risk_changes", "DELETE",
        f"{PROJECT_ENTITY_PATH}/changes/risk", PROJECT_ID, PROJECT_ENTITY_ID,
    ),
    ep(
        "project_entity", "project_entity_supply_chain", "GET",
        f"{PROJECT_ENTITY_PATH}/supply_chain/upstream", PROJECT_ID, PROJECT_ENTITY_ID,
        product=["8471"], risk=["sanctioned"], max_depth=3, min_date="2023-01-01",
        query=[("product", "8471"), ("risk", "sanctioned"), ("min_date", "2023-01-01"), ("max_depth", "3")],
    ),
    ep(
        "project_entity", "get_project_entity_risk_summary", "GET",
        f"{PROJECT_ENTITY_PATH}/risk_summary", PROJECT_ID, PROJECT_ENTITY_ID,
        filter=ProjectEntityRiskSummaryFilters(risk_category=["sanctions", "export_controls"]),
        query=[("filter[risk_category]", "sanctions"), ("filter[risk_category]", "export_controls")],
    ),
    ep(
        "project_entity", "project_entity_supply_chain_summary", "GET",
        f"{PROJECT_ENTITY_PATH}/supply_chain/upstream_summary", PROJECT_ID, PROJECT_ENTITY_ID,
        risk_factors=["sanctioned"], countries=["CHN"], limit=100,
        query=[("risk_factors", "sanctioned"), ("countries", "CHN"), ("limit", "100")],
    ),
    ep(
        "project_entity_attributes", "get_project_entity_attributes", "GET",
        f"{PROJECT_ENTITY_PATH}/attributes", PROJECT_ID, PROJECT_ENTITY_ID,
    ),
    ep(
        "project_entity_attributes", "create_project_entity_attribute", "POST",
        f"{PROJECT_ENTITY_PATH}/attributes", PROJECT_ID, PROJECT_ENTITY_ID,
        request=CreateProjectEntityAttributeRequest(field="name", value="ACME", match_resolution=True),
        json={"field": "name", "value": "ACME", "match_resolution": True},
    ),
    ep(
        "project_entity_attributes", "update_project_entity_attribute", "PUT",
        f"{PROJECT_ENTITY_PATH}/attributes/attr_7", PROJECT_ID, PROJECT_ENTITY_ID, "attr_7",
        request=UpdateProjectEntityAttributeRequest(field="country", value="USA", match_resolution=False),
        json={"field": "country", "value": "USA", "match_resolution": False},
    ),
    ep(
        "project_entity_attributes", "delete_project_entity_attribute", "DELETE",
        f"{PROJECT_ENTITY_PATH}/attributes/attr_7", PROJECT_ID, PROJECT_ENTITY_ID, "attr_7",
    ),
    ep(
        "project_entity_supply_chain_snapshots", "get_project_entity_supply_chain_snapshots", "GET",
        f"{PROJECT_ENTITY_PATH}/supply_chain/snapshots", PROJECT_ID, PROJECT_ENTITY_ID,
    ),
    ep(
        "project_entity_supply_chain_snapshots", "get_project_entity_supply_chain_snapshot_by_id", "GET",
        f"{PROJECT_ENTITY_PATH}/supply_chain/snapshots/snap_1", PROJECT_ID, PROJECT_ENTITY_ID, "snap_1",
    ),
    ep(
        "project_entity_supply_chain_snapshots", "create_project_entity_supply_chain_snapshot", "POST",
        f"{PROJECT_ENTITY_PATH}/supply_chain/snapshots", PROJECT_ID, PROJECT_ENTITY_ID,
        request=CreateProjectEntitySupplyChainSnapshotRequest(label="baseline"), json={"label": "baseline"},
    ),
    ep(
        "project_entity_supply_chain_snapshots", "delete_project_entity_supply_chain_snapshot_by_id", "DELETE",
        f"{PROJECT_ENTITY_PATH}/supply_chain/snapshots/snap_1", PROJECT_ID, PROJECT_ENTITY_ID, "snap_1",
    ),
    ep(
        "record", "get_record", "GET", "/v1/record/rec_1", "rec_1",
        references_limit=10, references_offset=20,
        query=[("references.limit", "10"), ("references.offset", "20")],
    ),
    ep(
        "resolution", "resolution", "GET", "/v1/resolution",
        name="ACME Corp", country="USA", type="company", limit=5, search_fallback=True,
        query=[("limit", "5"), ("name", "ACME Corp"), ("country", "USA"), ("type", "company"),
               ("search_fallback", "true")],
        statuses=SEARCH_STATUSES,
    ),
    ep(
        "resolution", "resolution_post", "POST", "/v1/resolution",
        request=ResolutionBody(name=["ACME"], address=["1 Main St"]), limit=3,
        query=[("limit", "3")], json={"name": ["ACME"], "address": ["1 Main St"]},
        statuses=SEARCH_STATUSES,
    ),
    ep(
        "resolution", "resolution_persisted", "POST", f"/v1/resolution/persisted/{PROJECT_ID}", PROJECT_ID,
        request=ResolutionBody(name=["ACME"], tags=["batch-1"]), offset=10,
        query=[("offset", "10")], json={"name": ["ACME"], "tags": ["batch-1"]},
        statuses=SEARCH_STATUSES,
    ),
    ep(
        "resolution", "resolution_upload", "POST", f"/v1/projects/{PROJECT_ID}/resolutions", PROJECT_ID,
        request=ResolutionUploadBody(filename="rows.csv", data=[ResolutionBody(name=["ACME"])]),
        json={"filename": "rows.csv", "data": [{"name": ["ACME"]}]},
        statuses=SEARCH_STATUSES,
    ),
    ep(
        "resource", "save_entity", "POST", "/v1/resource/entity",
        request=SaveEntityRequest(type="entity", project=PROJECT_ID, entity_id="ent_1", label="watch"),
        json={"type": "entity", "project": PROJECT_ID, "entity_id": "ent_1", "label": "watch"},
    ),
    ep("resource", "delete_resource", "DELETE", "/v1/resource/entity/res_1", "entity", "res_1"),
    ep(
        "search", "search_entity", "POST", "/v1/search/entity",
        q="ACME", limit=10, fields=["name"], filter=FilterList(country=["USA"]), facets=True,
        query=[("limit", "10")],
        json={"q": "ACME", "fields": ["name"], "filter": {"country": ["USA"]}, "facets": True},
        statuses=SEARCH_STATUSES,
    ),
    ep(
        "search", "search_entity_get", "GET", "/v1/search/entity",
        q="ACME", offset=20, fields="name", advanced=True,
        query=[("q", "ACME"), ("offset", "20"), ("fields", "name"), ("advanced", "true")],
        statuses=SEARCH_STATUSES,
    ),
    ep(
        "search", "search_record", "POST", "/v1/search/record",
        q="ACME", offset=5, filter=FilterList(source=["src_1"]),
        query=[("offset", "5")], json={"q": "ACME", "filter": {"source": ["src_1"]}},
        statuses=SEARCH_STATUSES,
    ),
    ep(
        "search", "search_record_get", "GET", "/v1/search/record",
        q="ACME", limit=1, facets=False,
        query=[("q", "ACME"), ("limit", "1"), ("facets", "false")],
        statuses=SEARCH_STATUSES,
    ),
    ep(
        "supply_chain", "upstream_trade_traversal", "GET", "/v1/supply_chain/upstream/ent_1", "ent_1",
        product=["8471"], not_countries=["CHN"], tier_1_shipment_country=["VNM"], max_depth=2,
        query=[("product", "8471"), ("-countries", "CHN"), ("tier1_shipment_country", "VNM"), ("max_depth", "2")],
    ),
    ep(
        "trade", "search_shipments", "POST", "/v1/trade/search/shipments",
        q="steel", limit=10, filter=TradeFilterList(hs_code=["7208"]), facets=True,
        query=[("limit", "10")], json={"q": "steel", "filter": {"hs_code": ["7208"]}, "facets": True},
        statuses=(400, 401, 405, 429, 500),
    ),
    ep(
        "trade", "search_suppliers", "POST", "/v1/trade/search/suppliers",
        q="steel", offset=10, query=[("offset", "10")], json={"q": "steel"},
        statuses=(400, 401, 405, 429, 500),
    ),
    ep(
        "trade", "search_buyers", "POST", "/v1/trade/search/buyers",
        filter=TradeFilterList(buyer_country=["USA"]), json={"filter": {"buyer_country": ["USA"]}},
        statuses=(400, 401, 405, 429, 500),
    ),
    ep(
        "traversal", "traversal", "GET", "/v1/traversal/ent_1", "ent_1",
        max_depth=3, relationships="shareholder_of", sanctioned=True, min_shares=25,
        query=[("max_depth", "3"), ("relationships", "shareholder_of"), ("sanctioned", "true"),
               ("min_shares", "25")],
        statuses=STANDARD_AND_GATEWAY_STATUSES,
    ),
    ep(
        "traversal", "ubo", "GET", "/v1/ubo/ent_1", "ent_1",
        limit=10, pep=True, query=[("limit", "10"), ("pep", "true")], statuses=STANDARD_AND_GATEWAY_STATUSES,
    ),
    ep(
        "traversal", "ownership", "GET", "/v1/downstream/ent_1", "ent_1",
        countries="USA", query=[("countries", "USA")], statuses=STANDARD_AND_GATEWAY_STATUSES,
    ),
    ep(
        "traversal", "watchlist", "GET", "/v1/watchlist/ent_1", "ent_1",
        offset=5, query=[("offset", "5")], statuses=STANDARD_AND_GATEWAY_STATUSES,
    ),
    ep(
        "traversal", "shortest_path", "GET", "/v1/shortest_path",
        entities=["ent_1", "ent_2"], query=[("entities", "ent_1"), ("entities", "ent_2")],
        statuses=STANDARD_AND_GATEWAY_STATUSES,
    ),
]
# fmt: on
