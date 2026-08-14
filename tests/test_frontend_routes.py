"""
Integration tests for frontend template routes.
"""
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_index_route_returns_200():
    """Test that the landing page renders successfully."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/")
    assert response.status_code == 200
    assert "ASR Service" in response.text


@pytest.mark.asyncio
async def test_login_route_returns_200():
    """Test that the login page renders successfully."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/login")
    assert response.status_code == 200
    assert "Login" in response.text


@pytest.mark.asyncio
async def test_register_route_returns_200():
    """Test that the register page renders successfully."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/register")
    assert response.status_code == 200
    assert "Register" in response.text


@pytest.mark.asyncio
async def test_logout_route_redirects_to_login():
    """Test that logout redirects to the login page."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/logout", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


@pytest.mark.asyncio
async def test_dashboard_without_auth_redirects_to_login():
    """Test that /dashboard without auth redirects to /login (303) instead of JSON 401."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/dashboard", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


@pytest.mark.asyncio
async def test_dashboard_with_invalid_token_redirects_to_login():
    """Test that /dashboard with an invalid token redirects to /login (303)."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get(
            "/dashboard",
            headers={"Authorization": "Bearer invalidtoken123"},
            follow_redirects=False,
        )
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


@pytest.mark.asyncio
async def test_login_page_has_navigation():
    """Test that login page navigates to register via window.location.href."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/login")
    assert response.status_code == 200
    assert "window.location.href" in response.text
    assert "alert('Redirect to register page')" not in response.text


@pytest.mark.asyncio
async def test_register_page_has_navigation():
    """Test that register page navigates to login via window.location.href."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/register")
    assert response.status_code == 200
    assert "window.location.href" in response.text
    assert "alert('Redirect to login page')" not in response.text


@pytest.mark.asyncio
async def test_dashboard_renders_tables(client, test_user, test_audio_file):
    """Test that the dashboard renders My Files and My Requests tables."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert "Upload Audio File" in response.text
    assert "My Files" in response.text
    assert "My Requests" in response.text
    assert "wavesurfer.min.js" in response.text


@pytest.mark.asyncio
async def test_dashboard_includes_js_functions(client, test_user, test_audio_file):
    """Test that the dashboard includes all required JavaScript functions."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    for fn_name in ["loadFiles", "loadRequests", "renderFileTable", "renderRequestTable",
                    "openAudioModal", "closeAudioModal", "retryRequest", "viewTranscript",
                    "exportTxt", "showToast", "renderPagination", "updatePolling",
                    "submitTranscriptionRequest"]:
        assert fn_name in response.text, f"Missing JS function: {fn_name}"


@pytest.mark.asyncio
async def test_dashboard_has_search_filter_and_polling(client, test_user, test_audio_file):
    """Test that the dashboard includes search/filter controls and polling."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert "search-files" in response.text
    assert "search-transcription" in response.text
    assert "filter-status" in response.text
    assert "setInterval" in response.text  # polling
    assert "visibilitychange" in response.text  # page visibility API


@pytest.mark.asyncio
async def test_dashboard_download_link_not_disabled(client, test_user, test_audio_file):
    """Test that download links are not disabled."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    # The old disabled link should not be present
    assert 'class="btn btn-outline-secondary btn-sm disabled"' not in response.text


@pytest.mark.asyncio
async def test_dashboard_has_submit_transcription_button(client, test_user, test_audio_file):
    """Test that the dashboard includes a Submit Transcription button in file rows."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert "Submit Transcription" in response.text
    assert "submitTranscriptionRequest" in response.text


@pytest.mark.asyncio
async def test_dashboard_has_audio_and_transcript_modals(client, test_user, test_audio_file):
    """Test that the dashboard includes audio and transcript modals."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert "audioModal" in response.text
    assert "transcriptModal" in response.text
    assert "audio-waveform" in response.text
    assert "transcript-text" in response.text
