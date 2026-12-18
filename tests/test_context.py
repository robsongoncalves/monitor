import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from examples.orchestrator_context.app import app
from examples.orchestrator_context.tasks import AnswerTasks
from monitor import FileEventStore, get_current_monitor, monitor, request_context


def context(path, identifier):
    return request_context(
        chat_id=identifier,
        user_id=f"user-{identifier}",
        message_id=f"message-{identifier}",
        request_id=identifier,
        log_dir=path,
    )


def test_missing_nested_and_exception_cleanup(tmp_path):
    with pytest.raises(RuntimeError, match="Nenhum monitor"):
        monitor.progress("test", "Sem contexto")
    with context(tmp_path, "outer") as outer:
        assert get_current_monitor() is outer
        monitor.start()
        with pytest.raises(ValueError, match="demo"):
            with context(tmp_path, "inner"):
                monitor.start()
                raise ValueError("demo")
        assert get_current_monitor() is outer
        monitor.complete()
    with pytest.raises(RuntimeError, match="Nenhum monitor"):
        get_current_monitor()
    # O contexto só associa: não registra conclusão/falha implicitamente.
    assert FileEventStore(tmp_path).request_progress("inner").state == "running"


def test_async_tasks_and_to_thread_are_isolated(tmp_path):
    async def worker(identifier):
        with context(tmp_path, identifier):
            await asyncio.to_thread(monitor.start)
            await asyncio.sleep(0)
            assert monitor.request_id == identifier
            await asyncio.to_thread(monitor.progress, "work", "Trabalhando")
            await asyncio.to_thread(monitor.complete)

    async def run():
        await asyncio.gather(*(worker(f"request-{i}") for i in range(8)))
        with pytest.raises(RuntimeError):
            get_current_monitor()

    asyncio.run(run())
    for i in range(8):
        events = FileEventStore(tmp_path).read_events(chat_id=f"request-{i}").events
        assert len(events) == 3
        assert {event.request_id for event in events} == {f"request-{i}"}


def test_example_concurrent_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("MONITOR_LOG_DIR", str(tmp_path))
    with TestClient(app) as client:

        def send(index):
            return client.post(
                "/generate_answer/",
                json={
                    "chat_id": f"chat-{index}",
                    "user_id": f"user-{index}",
                    "message_id": f"message-{index}",
                    "user_query": "Pergunta demonstrativa",
                },
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(send, range(6)))
    store = FileEventStore(tmp_path)
    for index, response in enumerate(responses):
        assert response.status_code == 200
        request_id = response.json()["request_id"]
        progress = store.request_progress(request_id)
        assert progress.state == "completed"
        assert progress.chat_id == f"chat-{index}"
        assert progress.user_id == f"user-{index}"
        events = store.read_events(chat_id=f"chat-{index}").events
        assert [e.stage for e in events] == [
            "started",
            "context_retrieval",
            "context_retrieval",
            "build_prompt",
            "llm_create",
            "llm_invoke",
            "prepare_response",
            "completed",
        ]


@pytest.mark.parametrize("request_fields", [{}, {"request_id": None}, {"request_id": "caller-id"}])
def test_example_request_id_generated_or_preserved(tmp_path, monkeypatch, request_fields):
    monkeypatch.setenv("MONITOR_LOG_DIR", str(tmp_path))
    payload = {
        "chat_id": "same-chat",
        "user_id": "same-user",
        "message_id": "same-message",
        "user_query": "Pergunta",
        **request_fields,
    }
    with TestClient(app) as client:
        response = client.post("/generate_answer/", json=payload)
        assert response.status_code == 200
        request_id = response.json()["request_id"]
        if request_fields.get("request_id"):
            assert request_id == "caller-id"
        else:
            assert str(UUID(request_id)) == request_id
            second = client.post("/generate_answer/", json=payload)
            assert second.status_code == 200
            assert second.json()["request_id"] != request_id
    store = FileEventStore(tmp_path)
    progress = store.request_progress(request_id)
    assert progress.chat_id == "same-chat"
    assert progress.state == "completed"
    events = store.read_events(chat_id="same-chat", request_id=request_id).events
    assert len(events) == 8
    assert {event.request_id for event in events} == {request_id}


def test_example_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("MONITOR_LOG_DIR", str(tmp_path))

    def fail(*args):
        raise ValueError("Erro tecnico privado")

    monkeypatch.setattr(AnswerTasks, "invoke_model", fail)
    with TestClient(app) as client:
        response = client.post(
            "/generate_answer/",
            json={
                "chat_id": "failed-chat",
                "user_id": "user",
                "message_id": "message",
                "request_id": "failed-request",
                "user_query": "Pergunta",
            },
        )
    assert response.status_code == 500
    assert "Erro tecnico" not in response.text
    assert FileEventStore(tmp_path).request_progress("failed-request").state == "failed"
    with pytest.raises(RuntimeError):
        get_current_monitor()
