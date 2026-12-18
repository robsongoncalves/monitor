"""Defina MONITOR_LOG_DIR e execute uv run python examples/application_integration.py."""

import os

from monitor_orchestrator import ProcessingLogger


def process_task(chat_id: str, user_id: str, message_id: str) -> dict[str, str]:
    monitor = ProcessingLogger(
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        log_dir=os.environ["MONITOR_LOG_DIR"],
    )
    monitor.start(application="example-app")
    # Substitua pelo processamento real. O mesmo request_id acompanha todas as etapas.
    with monitor.step("reading_input", "Lendo dados de entrada"):
        documents = ["documento de exemplo"]
    with monitor.step("processing_data", "Processando dados"):
        result = f"Resultado produzido com {len(documents)} documento(s)."
    monitor.complete()
    return {"request_id": monitor.request_id, "result": result}


if __name__ == "__main__":
    print(process_task("application-demo", "user-demo", "message-demo"))
