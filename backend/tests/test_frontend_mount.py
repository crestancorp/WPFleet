from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_root_serves_index_html():
    """Verify GET / returns 200 and serves the index.html frontend shell."""
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "WPFleet" in response.text
    assert "app-content" in response.text
    assert "toast-container" in response.text


def test_static_css_asset():
    """Verify GET /css/style.css returns 200 with CSS content."""
    response = client.get("/css/style.css")
    assert response.status_code == 200
    assert ":root" in response.text or "sidebar" in response.text


def test_static_js_api_asset():
    """Verify GET /js/api.js returns 200 with API client logic."""
    response = client.get("/js/api.js")
    assert response.status_code == 200
    assert "setAuth" in response.text
    assert "Authorization" in response.text


def test_static_js_components_asset():
    """Verify GET /js/components.js returns 200 with component library."""
    response = client.get("/js/components.js")
    assert response.status_code == 200
    assert "renderStatusBadge" in response.text
    assert "renderTable" in response.text


def test_static_js_app_asset():
    """Verify GET /js/app.js returns 200 with router and app logic."""
    response = client.get("/js/app.js")
    assert response.status_code == 200
    assert "router" in response.text
    assert "#/login" in response.text
    assert "#/setup" in response.text


def test_pages_login_template():
    """Verify GET /pages/login.html returns 200 with login form template."""
    response = client.get("/pages/login.html")
    assert response.status_code == 200
    assert "login-form" in response.text
    assert "login-username" in response.text


def test_pages_setup_template():
    """Verify GET /pages/setup.html returns 200 with setup form template."""
    response = client.get("/pages/setup.html")
    assert response.status_code == 200
    assert "workspace-setup-form" in response.text
    assert "setup-aws-account-id" in response.text


def test_api_health_route_preserved():
    """Verify API endpoints are not shadowed by the static root mount."""
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


def test_nonexistent_static_file_returns_404():
    """Verify non-existent static path returns 404."""
    response = client.get("/css/nonexistent_file_xyz.css")
    assert response.status_code == 404
