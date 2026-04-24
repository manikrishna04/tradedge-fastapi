from fastapi.testclient import TestClient

from app.api.routes.xflow import get_xflow_client
from app.main import app


class FakeXflowClient:
    def request_json(self, path, *, method="GET", headers=None, body=None, query=None):
        if path == "accounts" and method == "GET":
            return {"data": [], "has_next": False}

        if path == "accounts" and method == "POST":
            return {
                "id": "account_test_123",
                "type": "user",
                "status": "draft",
                "nickname": body["nickname"],
                "business_details": body["business_details"],
            }

        if path.startswith("accounts/") and method == "GET":
            account_id = path.split("/", 1)[1]
            return {"id": account_id, "type": "user", "status": "draft"}

        if path == "addresses":
            return {"data": []}

        if path == "persons":
            return {"data": []}

        if path == "balance":
            return {"available": []}

        if path == "transfers":
            return {"data": []}

        raise AssertionError(f"Unhandled path in fake client: {path} {method}")

    def upload_file(self, **kwargs):
        return {"id": "file_123", "purpose": kwargs["purpose"]}


client = TestClient(app)


def setup_function():
    app.dependency_overrides.clear()


def teardown_function():
    app.dependency_overrides.clear()


def test_openapi_schema_is_available():
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.json()["openapi"].startswith("3.")


def test_healthcheck():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_purpose_codes_route():
    response = client.get("/api/xflow/purpose-codes")
    assert response.status_code == 200
    payload = response.json()
    assert "purposeCodes" in payload
    assert len(payload["purposeCodes"]) > 5


def test_create_account_route_uses_fake_xflow_client():
    app.dependency_overrides[get_xflow_client] = lambda: FakeXflowClient()

    response = client.post(
        "/api/xflow/create-account",
        json={
            "countryCode": "in",
            "dba": "TradEdge Labs",
            "email": "ops@tradedge.test",
            "legalName": "TradEdge Private Limited",
            "businessType": "pvt_ltd",
        },
    )

    assert response.status_code == 200
    account = response.json()["account"]
    assert account["id"] == "account_test_123"
    assert account["business_details"]["physical_address"]["country"] == "IN"


def test_create_payout_validation_error():
    response = client.post(
        "/api/xflow/create-payout",
        json={
            "amountInr": 0,
            "exporterAccountId": "",
            "referenceId": "",
        },
    )
    assert response.status_code == 422
