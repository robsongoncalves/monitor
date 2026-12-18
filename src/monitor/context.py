"""Acesso ao gravador da execução atual sem propagar argumentos entre serviços."""

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from .models import ProgressEvent
from .sdk import ProcessingLogger
from .storage import FileEventStore

_current: ContextVar[ProcessingLogger | None] = ContextVar("monitor_current", default=None)


def get_current_monitor() -> ProcessingLogger:
    """Obtém a instância atual; ausência de contexto é erro de integração."""
    instance = _current.get()
    if instance is None:
        raise RuntimeError("Nenhum monitor ativo. Abra request_context na entrada da execução.")
    return instance


@contextmanager
def request_context(
    *,
    chat_id: str,
    user_id: str,
    message_id: str,
    request_id: str | None = None,
    log_dir: str | Path = "./data/processing",
    store: FileEventStore | None = None,
):
    """Associa uma instância; não emite eventos nem encerra a execução automaticamente."""
    instance = ProcessingLogger(
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        request_id=request_id,
        log_dir=log_dir,
        store=store,
    )
    token = _current.set(instance)
    try:
        yield instance
    finally:
        _current.reset(token)


class _MonitorProxy:
    """Resolve o contexto a cada chamada, sem guardar uma instância global."""

    @property
    def request_id(self) -> str:
        return get_current_monitor().request_id

    def start(self, description: str = "Processamento iniciado", **metadata: Any) -> ProgressEvent:
        return get_current_monitor().start(description, **metadata)

    def progress(self, stage: str, description: str, **metadata: Any) -> ProgressEvent:
        return get_current_monitor().progress(stage, description, **metadata)

    def complete(
        self, description: str = "Processamento concluído", **metadata: Any
    ) -> ProgressEvent:
        return get_current_monitor().complete(description, **metadata)

    def fail(
        self, description: str = "Não foi possível concluir o processamento", **metadata: Any
    ) -> ProgressEvent:
        return get_current_monitor().fail(description, **metadata)

    def cancel(
        self, description: str = "Processamento cancelado", **metadata: Any
    ) -> ProgressEvent:
        return get_current_monitor().cancel(description, **metadata)

    def step(self, stage: str, description: str):
        return get_current_monitor().step(stage, description)


monitor = _MonitorProxy()
