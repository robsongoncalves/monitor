import json
from concurrent.futures import ProcessPoolExecutor

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from monitor_orchestrator import FileEventStore, ProcessingLogger
from monitor_orchestrator.config import Settings
from monitor_orchestrator.main import create_app
from monitor_orchestrator.models import EventInput, State
from monitor_orchestrator.storage import StorageCorruptionError


def make_logger(path, request_id="request-1", chat_id="chat-1"):
    return ProcessingLogger(
        log_dir=path,
        chat_id=chat_id,
        request_id=request_id,
        user_id="user-1",
        message_id="message-1",
    )


def append_in_process(path, index):
    return make_logger(path, request_id=f"request-{index}").start().cursor


def test_chat_file_and_request_isolation(tmp_path):
    first = make_logger(tmp_path)
    second = make_logger(tmp_path, "request-2")
    first.start()
    second.start()
    first.progress("search", "Buscando informações", count=2)
    first.complete()
    page = FileEventStore(tmp_path).read_events(chat_id="chat-1")
    assert len(page.events) == 4
    assert (tmp_path / "chat-1.log").is_file()
    assert len((tmp_path / "chat-1.log").read_text(encoding="utf-8").splitlines()) == 4
    progress = FileEventStore(tmp_path).request_progress("request-1")
    assert progress.state == State.COMPLETED
    assert progress.sequence == 3
    assert FileEventStore(tmp_path).request_progress("request-2").state == State.RUNNING
    with pytest.raises(ValueError, match="encerrado"):
        first.progress("late", "Não permitido")
    with pytest.raises(ValueError, match="outro contexto"):
        make_logger(tmp_path, "request-2", "chat-2").start()


def test_pagination_restart_and_ack(tmp_path):
    for index in range(5):
        make_logger(tmp_path, f"request-{index}", f"chat-{index % 2}").start()
    store = FileEventStore(tmp_path)
    first = store.read_events(limit=2)
    assert first.has_more
    assert first.next_cursor == 2
    assert store.consumer_cursor("n8n") == 0  # GET não confirma consumo
    assert store.acknowledge("n8n", first.next_cursor) == 2
    reopened = FileEventStore(tmp_path)
    assert reopened.consumer_cursor("n8n") == 2
    second = reopened.read_events(after=2, limit=10)
    assert [e.cursor for e in second.events] == [3, 4, 5]
    assert not second.has_more
    with pytest.raises(ValueError):
        reopened.acknowledge("n8n", 1)
    with pytest.raises(ValueError):
        reopened.acknowledge("n8n", 100)


@pytest.mark.parametrize("chat_id", ["../escape", "a/b", "a\\b", "CON", "a:stream", "", "x."])
def test_unsafe_chat_ids_rejected(tmp_path, chat_id):
    with pytest.raises((ValueError, ValidationError)):
        make_logger(tmp_path, chat_id=chat_id)
    assert not list(tmp_path.glob("*.log"))


def test_interrupted_append_and_corrupt_complete_line(tmp_path):
    monitor = make_logger(tmp_path)
    monitor.start()
    path = tmp_path / "chat-1.log"
    with path.open("ab") as handle:
        handle.write(b'{"interrupted":')
    assert len(FileEventStore(tmp_path).read_events().events) == 1
    monitor.complete()
    assert len(FileEventStore(tmp_path).read_events().events) == 2
    with path.open("ab") as handle:
        handle.write(b'{"corrupt":true}\n')
    with pytest.raises(StorageCorruptionError):
        FileEventStore(tmp_path).read_events()


def test_independent_processes_do_not_interleave(tmp_path):
    with ProcessPoolExecutor(max_workers=3) as pool:
        cursors = list(pool.map(append_in_process, [str(tmp_path)] * 9, range(9)))
    assert sorted(cursors) == list(range(1, 10))
    assert len(FileEventStore(tmp_path).read_events().events) == 9


def test_step_records_failure_without_exposing_exception(tmp_path):
    monitor = make_logger(tmp_path)
    monitor.start()
    with pytest.raises(RuntimeError, match="segredo"):
        with monitor.step("model", "Consultando modelo"):
            raise RuntimeError("segredo técnico")
    events = FileEventStore(tmp_path).read_events().events
    assert events[-1].state == State.FAILED
    assert "segredo" not in events[-1].model_dump_json()


def test_api_swagger_auth_read_ingest_and_ack(tmp_path):
    settings = Settings(log_dir=tmp_path, api_key=SecretStr("test-key"))
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/docs").status_code == 200
        assert "X-API-Key" in json.dumps(client.get("/openapi.json").json())
        assert client.get("/progress-events").status_code == 401
        client.headers["X-API-Key"] = "test-key"
        body = EventInput(
            chat_id="chat-1",
            request_id="request-1",
            user_id="user-1",
            message_id="message-1",
            stage="search",
            description="Buscando",
        )
        response = client.post("/events", json=body.model_dump(mode="json"))
        assert response.status_code == 201
        assert response.json()["cursor"] == 1
        assert client.get("/requests/request-1/progress").json()["stage"] == "search"
        assert len(client.get("/chats/chat-1/events").json()["events"]) == 1
        assert client.get("/requests/missing/progress").status_code == 404
        assert client.get("/progress-events?limit=0").status_code == 422
        assert client.get("/chats/CON/events").status_code == 400
        assert (
            client.post(
                "/progress-events/ack", json={"consumer_id": "n8n", "cursor": 1}
            ).status_code
            == 200
        )
        assert client.get("/progress-events?consumer_id=n8n").json()["events"] == []
        assert client.get("/progress-events?after=0").json()["events"]  # replay explícito
        assert client.get("/consumers/n8n").json()["cursor"] == 1
