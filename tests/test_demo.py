import time

from fastapi.testclient import TestClient
from pydantic import SecretStr

from monitor_orchestrator.config import Settings
from monitor_orchestrator.main import create_app
from monitor_orchestrator.storage import FileEventStore


def test_demo_returns_before_completion_and_allows_polling(tmp_path):
    settings = Settings(log_dir=tmp_path, api_key=SecretStr("test-key"))
    with TestClient(create_app(settings, demo_interval_seconds=0.03)) as client:
        body = {"chat_id": "chat-test", "user_id": "user-test", "message_id": "message-test"}
        assert client.post("/demo/process", json=body).status_code == 401
        client.headers["X-API-Key"] = "test-key"
        result = client.post("/demo/process", json=body)
        assert result.status_code == 202
        started = result.json()
        assert started["duration_seconds"] == 300
        assert started["state"] == "running"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            progress = client.get(started["progress_path"]).json()
            if progress["state"] == "completed":
                break
            time.sleep(0.02)
        assert progress["state"] == "completed"
        events = client.get(started["events_path"]).json()["events"]
        assert len(events) == 6
        assert [e["metadata"]["minute"] for e in events] == [0, 1, 2, 3, 4, 5]
        assert all(e["metadata"]["is_test"] for e in events)
        # Outra execução no mesmo chat recebe um ID próprio.
        second = client.post("/demo/process", json=body).json()
        assert second["request_id"] != started["request_id"]


def test_shutdown_records_cancellation(tmp_path):
    store = FileEventStore(tmp_path)
    with TestClient(create_app(Settings(log_dir=tmp_path), store)) as client:
        result = client.post(
            "/demo/process",
            json={
                "chat_id": "chat-test",
                "user_id": "user-test",
                "message_id": "message-test",
            },
        ).json()
        assert client.get(result["progress_path"]).json()["state"] == "running"
    assert store.request_progress(result["request_id"]).state == "cancelled"
