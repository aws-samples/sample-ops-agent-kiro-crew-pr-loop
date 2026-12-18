import json

from error_handler import format_error_response


def test_format_error_response_without_details():
    response = format_error_response(404, "NOT_FOUND", "Account not found")
    assert response["statusCode"] == 404
    assert response["headers"]["Content-Type"] == "application/json"
    body = json.loads(response["body"])
    assert body == {"error": {"code": "NOT_FOUND", "message": "Account not found"}}


def test_format_error_response_with_details():
    response = format_error_response(
        400, "VALIDATION_ERROR", "Missing required field: name", {"field": "name"}
    )
    body = json.loads(response["body"])
    assert response["statusCode"] == 400
    assert body["error"]["details"] == {"field": "name"}


def test_format_error_response_server_error():
    response = format_error_response(500, "INTERNAL_ERROR", "Unexpected error")
    assert response["statusCode"] == 500
    assert json.loads(response["body"])["error"]["code"] == "INTERNAL_ERROR"
