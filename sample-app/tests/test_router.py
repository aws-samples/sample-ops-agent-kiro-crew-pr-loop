import json

import pytest

from router import parse_api_gateway_event, route_request


def test_parse_collection_get_with_query():
    event = {
        "httpMethod": "get",
        "path": "/accounts",
        "queryStringParameters": {"limit": "10"},
    }
    route = parse_api_gateway_event(event)
    assert route.http_method == "GET"
    assert route.resource_type == "accounts"
    assert route.resource_id is None
    assert route.query_params == {"limit": "10"}


def test_parse_item_put_with_json_body():
    event = {
        "httpMethod": "PUT",
        "path": "/opportunities/opp-001",
        "body": json.dumps({"stage": "Negotiation"}),
    }
    route = parse_api_gateway_event(event)
    assert route.resource_type == "opportunities"
    assert route.resource_id == "opp-001"
    assert route.body == {"stage": "Negotiation"}


def test_parse_search_path_has_no_resource_id():
    route = parse_api_gateway_event({"httpMethod": "GET", "path": "/team-members/search"})
    assert route.resource_type == "team-members"
    assert route.resource_id is None


def test_parse_rejects_unknown_resource():
    with pytest.raises(ValueError):
        parse_api_gateway_event({"httpMethod": "GET", "path": "/invoices"})


def test_parse_rejects_missing_method():
    with pytest.raises(ValueError):
        parse_api_gateway_event({"path": "/accounts"})


def test_parse_rejects_invalid_json_body():
    with pytest.raises(ValueError):
        parse_api_gateway_event({"httpMethod": "POST", "path": "/accounts", "body": "{not json"})


@pytest.mark.parametrize(
    "path,handler",
    [
        ("/accounts", "accounts"),
        ("/opportunities", "opportunities"),
        ("/team-members", "team-members"),
        ("/industries", "industries"),
    ],
)
def test_route_request_maps_each_resource(path, handler):
    route = parse_api_gateway_event({"httpMethod": "GET", "path": path})
    assert route_request(route) == handler
