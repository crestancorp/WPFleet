import pytest
from fastapi.testclient import TestClient

try:
    from app.main import app
except ImportError:
    from backend.app.main import app

client = TestClient(app)


def test_unmatched_api_does_not_exist_returns_json_404():
    """Verify GET /api/does-not-exist returns 404 with JSON content-type and detail: Not Found."""
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert "application/json" in response.headers.get("content-type", "")
    assert response.json() == {"detail": "Not Found"}


def test_unmatched_api_v1_invalid_returns_json_404():
    """Verify GET /api/v1/invalid returns 404 JSON."""
    response = client.get("/api/v1/invalid")
    assert response.status_code == 404
    assert "application/json" in response.headers.get("content-type", "")
    assert response.json() == {"detail": "Not Found"}


def test_unmatched_api_root_and_trailing_slash_returns_json_404():
    """Verify /api and /api/ without subpaths return JSON 404."""
    for path in ["/api", "/api/"]:
        response = client.get(path)
        assert response.status_code == 404
        assert "application/json" in response.headers.get("content-type", "")
        assert response.json() == {"detail": "Not Found"}


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_unmatched_api_all_http_methods_return_json_404(method):
    """Verify non-GET HTTP methods on unmatched /api/* routes return 404 JSON."""
    client_method = getattr(client, method)
    response = client_method("/api/unknown/resource")
    assert response.status_code == 404
    assert "application/json" in response.headers.get("content-type", "")
    assert response.json() == {"detail": "Not Found"}


def test_valid_api_health_endpoint_preserved():
    """Verify GET /api/health returns 200 {"status": "ok", "version": "0.1.0"}."""
    response = client.get("/api/health")
    assert response.status_code == 200
    assert "application/json" in response.headers.get("content-type", "")
    data = response.json()
    assert data["status"] == "ok"
    assert data["version"] == "0.1.0"


def test_non_api_static_files_work_and_return_html():
    """Verify non-/api/ routes like / or /index.html work and return static HTML."""
    root_res = client.get("/")
    assert root_res.status_code == 200
    assert "text/html" in root_res.headers.get("content-type", "")
    assert "WPFleet" in root_res.text

    index_res = client.get("/index.html")
    assert index_res.status_code == 200
    assert "text/html" in index_res.headers.get("content-type", "")
    assert "WPFleet" in index_res.text


def test_static_assets_preserved():
    """Verify static assets are served properly by StaticFiles mount."""
    css_res = client.get("/css/style.css")
    assert css_res.status_code == 200
    assert "text/css" in css_res.headers.get("content-type", "")

    js_res = client.get("/js/app.js")
    assert js_res.status_code == 200
    assert "javascript" in js_res.headers.get("content-type", "")
