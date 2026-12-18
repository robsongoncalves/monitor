"""Registro de eventos incorporável ao processamento de qualquer aplicação Python."""

from contextlib import contextmanager
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

from .models import EventInput, ProgressEvent, State
from .storage import FileEventStore


class ProcessingLogger:
    def __init__(
        self,
        *,
        chat_id: str,
        user_id: str,
        message_id: str,
        request_id: str | None = None,
        log_dir: str | Path = "./data/processing",
        store: FileEventStore | None = None,
    ):
        self.store = store or FileEventStore(log_dir)
        self.context = dict(
            chat_id=chat_id,
            user_id=user_id,
            message_id=message_id,
            request_id=request_id or str(uuid4()),
        )
        EventInput(**self.context, stage="created", description="Processamento criado")

    @property
    def request_id(self) -> str:
        return self.context["request_id"]

    def _record(self, state: State, stage: str, description: str, **metadata: Any) -> ProgressEvent:
        return self.store.append(
            EventInput(
                **self.context, state=state, stage=stage, description=description, metadata=metadata
            )
        )

    def start(self, description: str = "Processamento iniciado", **metadata: Any) -> ProgressEvent:
        return self._record(State.RUNNING, "started", description, **metadata)

    def progress(self, stage: str, description: str, **metadata: Any) -> ProgressEvent:
        return self._record(State.RUNNING, stage, description, **metadata)

    def complete(
        self, description: str = "Processamento concluído", **metadata: Any
    ) -> ProgressEvent:
        return self._record(State.COMPLETED, "completed", description, **metadata)

    def fail(
        self, description: str = "Não foi possível concluir o processamento", **metadata: Any
    ) -> ProgressEvent:
        return self._record(State.FAILED, "failed", description, **metadata)

    def cancel(
        self, description: str = "Processamento cancelado", **metadata: Any
    ) -> ProgressEvent:
        return self._record(State.CANCELLED, "cancelled", description, **metadata)

    @contextmanager
    def step(self, stage: str, description: str):
        """Registra início/fim da etapa; em erro, encerra a requisição e relança a exceção."""
        start = monotonic()
        self.progress(stage, description, phase="started")
        try:
            yield self
        except Exception:
            # A exceção técnica deve ir ao logger operacional, não ao texto público do chat.
            self.fail("Falha durante uma etapa do processamento", failed_stage=stage)
            raise
        else:
            self.progress(
                stage,
                f"Etapa concluída: {description}",
                phase="completed",
                duration_seconds=round(monotonic() - start, 3),
            )
