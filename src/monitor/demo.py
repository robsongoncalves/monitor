"""Simulação local: cinco minutos sem bloquear o atendimento da API."""

import asyncio
from time import monotonic

import structlog

from .models import DemoInput, DemoStarted
from .sdk import ProcessingLogger
from .storage import FileEventStore

log = structlog.get_logger()


class DemoRunner:
    def __init__(self, store: FileEventStore, interval_seconds: float = 60):
        self.store = store
        self.interval_seconds = interval_seconds
        self.tasks: set[asyncio.Task] = set()

    async def start(self, value: DemoInput) -> DemoStarted:
        monitor = ProcessingLogger(**value.model_dump(), store=self.store)
        await asyncio.to_thread(
            monitor.start,
            "Teste iniciado: processamento de aproximadamente cinco minutos",
            is_test=True,
            minute=0,
            total_minutes=5,
        )
        task = asyncio.create_task(self._run(monitor), name=f"demo-{monitor.request_id}")
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        request_id = monitor.request_id
        return DemoStarted(
            request_id=request_id,
            chat_id=value.chat_id,
            progress_path=f"/requests/{request_id}/progress",
            events_path=f"/chats/{value.chat_id}/events?request_id={request_id}",
        )

    async def _run(self, monitor: ProcessingLogger):
        started = monotonic()
        messages = [
            ("reading", "Leitura dos dados de entrada concluída"),
            ("preparing", "Preparação dos dados concluída"),
            ("searching", "Busca de informações concluída"),
            ("generating", "Geração da resposta em andamento"),
        ]
        try:
            for minute in range(1, 6):
                await asyncio.sleep(self.interval_seconds)
                metadata = dict(
                    is_test=True,
                    minute=minute,
                    total_minutes=5,
                    elapsed_seconds=round(monotonic() - started, 2),
                )
                if minute == 5:
                    await asyncio.to_thread(
                        monitor.complete, "Minuto 5/5: processamento de teste concluído", **metadata
                    )
                else:
                    stage, description = messages[minute - 1]
                    await asyncio.to_thread(
                        monitor.progress, stage, f"Minuto {minute}/5: {description}", **metadata
                    )
        except asyncio.CancelledError:
            try:
                await asyncio.shield(
                    asyncio.to_thread(
                        monitor.cancel,
                        "Teste interrompido pelo encerramento do serviço",
                        is_test=True,
                    )
                )
            except Exception:
                log.exception("demo_cancellation_record_failed", request_id=monitor.request_id)
            raise
        except Exception:
            log.exception("demo_failed", request_id=monitor.request_id)
            try:
                await asyncio.to_thread(
                    monitor.fail, "Falha no processamento de teste", is_test=True
                )
            except Exception:
                log.exception("demo_failure_record_failed", request_id=monitor.request_id)

    async def shutdown(self):
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
