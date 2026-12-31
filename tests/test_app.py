from fastapi.testclient import TestClient

from harness.main import Settings, create_app


def test_liveness() -> None:
    response = TestClient(create_app(Settings(app_env="test"))).get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_versioned_readiness() -> None:
    client = TestClient(create_app(Settings(app_env="test")))
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_production_disables_api_docs() -> None:
    client = TestClient(create_app(Settings(app_env="production")))
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_cors_allow_list_is_parsed() -> None:
    settings = Settings(cors_origins="https://admin.example.test, http://localhost:5173")
    assert settings.parsed_cors_origins == [
        "https://admin.example.test",
        "http://localhost:5173",
    ]
