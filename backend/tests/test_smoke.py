import uuid

from fastapi.testclient import TestClient

from elderbuddy_backend.main import app


def test_health_returns_ok_and_request_id():
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/health")
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert body["data"]["status"] == "healthy"
        assert body["request_id"]
        assert response.headers["x-request-id"] == body["request_id"]


def test_chat_confirm_writes_database_once():
    session_id = "s_" + uuid.uuid4().hex[:8]
    marker = uuid.uuid4().hex[:6]
    title = "散步" + marker
    text = f"明天下午三点提醒我散步{marker}"

    with TestClient(app, raise_server_exceptions=False) as client:
        draft_response = client.post(
            "/api/v1/chat", json={"session_id": session_id, "text": text}
        )
        assert draft_response.status_code == 200
        draft = draft_response.json()
        assert draft["intent"] == "create_reminder"
        assert draft["confirmation_required"] is True
        assert draft["data"]["draft_id"]

        before = client.get("/api/v1/reminders").json()["data"]
        assert not [row for row in before if row["title"] == title]

        confirm_response = client.post(
            "/api/v1/chat", json={"session_id": session_id, "text": "确认"}
        )
        assert confirm_response.status_code == 200
        confirm = confirm_response.json()
        assert confirm["action_status"] == "completed"
        reminder_id = confirm["data"]["reminder"]["reminder_id"]

        after = client.get("/api/v1/reminders").json()["data"]
        saved = [row for row in after if row["reminder_id"] == reminder_id]
        assert len(saved) == 1
        assert saved[0]["title"] == title
        assert saved[0]["status"] == "confirmed"

        repeat_response = client.post(
            "/api/v1/chat", json={"session_id": session_id, "text": "确认"}
        )
        assert repeat_response.json()["data"].get("reason") == "no_pending_draft"

        final = client.get("/api/v1/reminders").json()["data"]
        assert len([row for row in final if row["reminder_id"] == reminder_id]) == 1


def test_unified_error_format():
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/api/v1/chat", json={"text": ""})
        assert response.status_code == 422
        body = response.json()
        assert body["ok"] is False
        assert body["error"]["code"] == "BAD_REQUEST"
        assert body["error"]["request_id"]
        assert body["error"]["details"]["errors"]
