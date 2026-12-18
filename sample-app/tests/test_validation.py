import pytest

from validation import (
    ValidationError,
    validate_account,
    validate_opportunity,
    validate_team_member,
)

ACCOUNT = {
    "name": "Example Corp",
    "domain": "example.com",
    "industry": "Technology",
    "annualRevenue": 1000000,
    "employeeCount": 250,
    "ownerId": "tm-001",
    "healthStatus": "Green",
    "healthScore": 90,
}

OPPORTUNITY = {
    "name": "Data platform",
    "accountId": "acc-001",
    "amount": 50000,
    "closeDate": "2027-01-31",
    "stage": "Qualified",
    "forecastCategory": "Pipeline",
    "ownerId": "tm-001",
    "probability": 40,
}

TEAM_MEMBER = {
    "name": "Pat Doe",
    "email": "pat@example.com",
    "role": "Account Executive",
    "quota": 1000000,
}


def test_validate_account_accepts_complete_record():
    validate_account(dict(ACCOUNT))


def test_validate_account_rejects_missing_field():
    data = dict(ACCOUNT)
    del data["domain"]
    with pytest.raises(ValidationError) as exc:
        validate_account(data)
    assert exc.value.field == "domain"


def test_validate_account_update_allows_partial_record():
    validate_account({"healthScore": 50}, is_update=True)


def test_validate_account_rejects_bad_health_status():
    data = dict(ACCOUNT, healthStatus="Blue")
    with pytest.raises(ValidationError) as exc:
        validate_account(data)
    assert exc.value.field == "healthStatus"


def test_validate_opportunity_accepts_complete_record():
    validate_opportunity(dict(OPPORTUNITY))


def test_validate_opportunity_rejects_missing_field():
    data = dict(OPPORTUNITY)
    del data["accountId"]
    with pytest.raises(ValidationError) as exc:
        validate_opportunity(data)
    assert exc.value.field == "accountId"


def test_validate_opportunity_rejects_bad_close_date():
    data = dict(OPPORTUNITY, closeDate="31/01/2027")
    with pytest.raises(ValidationError) as exc:
        validate_opportunity(data)
    assert exc.value.field == "closeDate"


def test_validate_opportunity_rejects_long_account_name():
    data = dict(OPPORTUNITY, accountName="x" * 256)
    with pytest.raises(ValidationError) as exc:
        validate_opportunity(data)
    assert exc.value.field == "accountName"


def test_validate_team_member_accepts_complete_record():
    validate_team_member(dict(TEAM_MEMBER))


def test_validate_team_member_rejects_missing_field():
    data = dict(TEAM_MEMBER)
    del data["email"]
    with pytest.raises(ValidationError) as exc:
        validate_team_member(data)
    assert exc.value.field == "email"


def test_validate_team_member_rejects_invalid_email():
    data = dict(TEAM_MEMBER, email="not-an-email")
    with pytest.raises(ValidationError) as exc:
        validate_team_member(data)
    assert exc.value.field == "email"
