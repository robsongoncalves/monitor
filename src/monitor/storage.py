"""Persistência JSONL. Um lock exclusivo coordena todos os leitores/escritores."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import portalocker

from .models import EventInput, EventPage, ProgressEvent, RequestProgress, State, safe_identifier


class StorageCorruptionError(RuntimeError):
    """Registro completo inválido: a API não deve ocultar a perda de dados."""


class FileEventStore:
    def __init__(self, log_dir: str | Path, lock_timeout: float = 10):
        self.root = Path(log_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock_timeout = lock_timeout

    def _lock(self):
        return portalocker.Lock(str(self.root / ".store.lock"), mode="a", timeout=self.lock_timeout)

    def _atomic_json(self, path: Path, value: object) -> None:
        temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            with temp.open("x", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)

    def _read_file(self, path: Path) -> list[ProgressEvent]:
        if not path.exists():
            return []
        result = []
        with path.open("rb") as handle:
            for line in handle:
                # Uma queda durante append pode deixar uma última linha incompleta.
                # Só linhas terminadas por newline são eventos confirmados.
                if not line.endswith(b"\n"):
                    break
                try:
                    result.append(ProgressEvent.model_validate_json(line))
                except ValueError as exc:
                    raise StorageCorruptionError(f"Registro inválido em {path.name}") from exc
        return result

    def _all_events(self) -> list[ProgressEvent]:
        events = [event for path in self.root.glob("*.log") for event in self._read_file(path)]
        return sorted(events, key=lambda event: event.cursor)

    def _watermark(self) -> int:
        path = self.root / ".sequence.json"
        if not path.exists():
            return max((e.cursor for e in self._all_events()), default=0)
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if type(value) is not int or value < 0:
                raise ValueError("invalid counter")
            return value
        except (ValueError, TypeError) as exc:
            raise StorageCorruptionError("Contador de eventos inválido") from exc

    def append(self, value: EventInput) -> ProgressEvent:
        value = EventInput.model_validate(value)
        if len(value.model_dump_json().encode("utf-8")) > 65536:
            raise ValueError("Evento excede o limite de 64 KiB")
        with self._lock():
            previous = [e for e in self._all_events() if e.request_id == value.request_id]
            if previous:
                last = previous[-1]
                if (last.chat_id, last.user_id, last.message_id) != (
                    value.chat_id,
                    value.user_id,
                    value.message_id,
                ):
                    raise ValueError("request_id já pertence a outro contexto")
                if last.state != State.RUNNING:
                    raise ValueError("Processamento já encerrado; use um novo request_id")
            cursor = self._watermark() + 1
            event = ProgressEvent(
                **value.model_dump(),
                event_id=str(uuid4()),
                cursor=cursor,
                sequence=len(previous) + 1,
                created_at=datetime.now(timezone.utc),
            )
            # Reservar antes de gravar evita reutilizar o cursor após uma queda.
            # Lacunas são válidas: o consumidor nunca deve assumir cursores consecutivos.
            self._atomic_json(self.root / ".sequence.json", cursor)
            path = self.root / f"{value.chat_id}.log"
            with path.open("a+b") as handle:
                handle.seek(0)
                data = handle.read()
                if data and not data.endswith(b"\n"):
                    handle.seek(data.rfind(b"\n") + 1)
                    handle.truncate()
                handle.seek(0, os.SEEK_END)
                handle.write((event.model_dump_json() + "\n").encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            return event

    def read_events(
        self,
        after: int = 0,
        limit: int = 100,
        chat_id: str | None = None,
        request_id: str | None = None,
        user_id: str | None = None,
    ) -> EventPage:
        if after < 0 or not 1 <= limit <= 1000:
            raise ValueError("Cursor ou limite inválido")
        if chat_id is not None:
            safe_identifier(chat_id)
        with self._lock():
            source = (
                self._read_file(self.root / f"{chat_id}.log") if chat_id else self._all_events()
            )
            events = [
                e
                for e in source
                if e.cursor > after
                and (request_id is None or e.request_id == request_id)
                and (user_id is None or e.user_id == user_id)
            ]
            page = events[:limit]
            return EventPage(
                events=page,
                next_cursor=page[-1].cursor if page else after,
                has_more=len(events) > limit,
            )

    def request_progress(self, request_id: str) -> RequestProgress | None:
        safe_identifier(request_id)
        with self._lock():
            events = [e for e in self._all_events() if e.request_id == request_id]
            if not events:
                return None
            last = events[-1]
            return RequestProgress(
                **last.model_dump(
                    include={
                        "request_id",
                        "chat_id",
                        "user_id",
                        "message_id",
                        "state",
                        "stage",
                        "description",
                        "sequence",
                    }
                ),
                updated_at=last.created_at,
                event_count=len(events),
            )

    def consumer_cursor(self, consumer_id: str) -> int:
        safe_identifier(consumer_id)
        with self._lock():
            return self._consumer_cursor(consumer_id)

    def _consumer_cursor(self, consumer_id: str) -> int:
        path = self.root / f".consumer-{consumer_id}.json"
        if not path.exists():
            return 0
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if type(value) is not int or value < 0:
                raise ValueError("invalid consumer cursor")
            return value
        except (ValueError, TypeError) as exc:
            raise StorageCorruptionError("Cursor do consumidor inválido") from exc

    def acknowledge(self, consumer_id: str, cursor: int) -> int:
        safe_identifier(consumer_id)
        with self._lock():
            if cursor < 0 or cursor > self._watermark():
                raise ValueError("Cursor fora do histórico conhecido")
            current = self._consumer_cursor(consumer_id)
            if cursor < current:
                raise ValueError("Confirmação não pode retroceder")
            self._atomic_json(self.root / f".consumer-{consumer_id}.json", cursor)
            return cursor
