"""API REST de ingestão e leitura do acompanhamento em arquivos."""

import logging
import secrets
from contextlib import asynccontextmanager
from typing import Annotated

import portalocker
import structlog
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

from .config import Settings
from .demo import DemoRunner
from .models import (
    Acknowledgement,
    DemoInput,
    DemoStarted,
    EventInput,
    EventPage,
    ProgressEvent,
    RequestProgress,
)
from .storage import FileEventStore, StorageCorruptionError

log = structlog.get_logger()


def create_app(
    settings: Settings | None = None,
    store: FileEventStore | None = None,
    *,
    demo_interval_seconds: float = 60,
) -> FastAPI:
    settings = settings or Settings()
    store = store or FileEventStore(settings.log_dir)
    demo = DemoRunner(store, interval_seconds=demo_interval_seconds)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logging.basicConfig(level=settings.log_level.upper(), format="%(message)s")
        structlog.configure(
            processors=[
                structlog.stdlib.add_log_level,
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.JSONRenderer(),
            ],
            logger_factory=structlog.stdlib.LoggerFactory(),
        )
        log.info("monitor_started")
        try:
            yield
        finally:
            await demo.shutdown()

    app = FastAPI(
        title="Monitor Orchestrator",
        version="0.1.0",
        lifespan=lifespan,
        description="Acompanhamento persistido em arquivos JSON Lines por chat.",
        swagger_ui_parameters={"persistAuthorization": True},
    )
    app.state.store = store
    app.state.demo = demo
    key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

    def authenticate(key: Annotated[str | None, Depends(key_header)]):
        expected = settings.api_key.get_secret_value()
        if expected and (not key or not secrets.compare_digest(key.encode(), expected.encode())):
            raise HTTPException(status_code=401, detail="Chave de API inválida")

    protected = [Depends(authenticate)]

    @app.exception_handler(ValueError)
    async def invalid_value(request: Request, exc: ValueError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(StorageCorruptionError)
    async def corrupt_storage(request: Request, exc: StorageCorruptionError):
        log.error("storage_corruption", error=str(exc))
        return JSONResponse(status_code=500, content={"detail": "Histórico de eventos corrompido"})

    @app.exception_handler(portalocker.exceptions.LockException)
    async def busy_storage(request: Request, exc: Exception):
        return JSONResponse(
            status_code=503,
            content={"detail": "Armazenamento ocupado; tente novamente"},
            headers={"Retry-After": "1"},
        )

    @app.get("/health", tags=["Saúde"])
    def health():
        return {"status": "ok"}

    @app.post(
        "/events",
        response_model=ProgressEvent,
        status_code=201,
        tags=["Eventos"],
        dependencies=protected,
    )
    def append_event(event: EventInput):
        """Alternativa HTTP à gravação direta pelo SDK."""
        return store.append(event)

    @app.post(
        "/demo/process",
        response_model=DemoStarted,
        status_code=202,
        tags=["Demonstração"],
        dependencies=protected,
    )
    async def demo_process(body: DemoInput):
        """Inicia teste de 5 minutos e retorna imediatamente.

        Registra um evento inicial e mais um a cada 60 segundos (o quinto encerra o teste).
        Consulte progress_path ou events_path em outra aba do Swagger, com X-API-Key.
        A tarefa roda neste processo e é cancelada em shutdown; não é uma fila durável.
        """
        return await demo.start(body)

    @app.get("/progress-events", response_model=EventPage, tags=["Eventos"], dependencies=protected)
    def progress_events(
        after: int | None = Query(None, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        consumer_id: str | None = None,
    ):
        """Feed global ordenado. GET não confirma entrega nem remove eventos."""
        cursor = (
            after
            if after is not None
            else (store.consumer_cursor(consumer_id) if consumer_id else 0)
        )
        return store.read_events(after=cursor, limit=limit)

    @app.post("/progress-events/ack", tags=["Consumo"], dependencies=protected)
    def acknowledge(body: Acknowledgement):
        """Confirmação cumulativa: confirma TODOS os eventos até o cursor informado."""
        return {
            "consumer_id": body.consumer_id,
            "cursor": store.acknowledge(body.consumer_id, body.cursor),
        }

    @app.get("/consumers/{consumer_id}", tags=["Consumo"], dependencies=protected)
    def consumer(consumer_id: str):
        return {"consumer_id": consumer_id, "cursor": store.consumer_cursor(consumer_id)}

    @app.get(
        "/chats/{chat_id}/events", response_model=EventPage, tags=["Chats"], dependencies=protected
    )
    def chat_events(
        chat_id: str,
        after: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        request_id: str | None = None,
    ):
        return store.read_events(after=after, limit=limit, chat_id=chat_id, request_id=request_id)

    @app.get(
        "/requests/{request_id}/progress",
        response_model=RequestProgress,
        tags=["Processamentos"],
        dependencies=protected,
    )
    def request_progress(request_id: str):
        progress = store.request_progress(request_id)
        if progress is None:
            raise HTTPException(status_code=404, detail="Processamento não encontrado")
        return progress

    return app


app = create_app()
