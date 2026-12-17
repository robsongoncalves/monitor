"""Execute com uv run python examples/orchestrator_integration.py."""

import os

from monitor_orchestrator import ProcessingLogger


def process_question(chat_id: str, user_id: str, message_id: str) -> dict[str, str]:
    monitor = ProcessingLogger(
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        log_dir=os.getenv("MONITOR_LOG_DIR", "./data/processing"),
    )
    monitor.start()
    # Substitua pelo processamento real. O mesmo request_id acompanha todas as etapas.
    with monitor.step("retrieving_documents", "Buscando documentos relevantes"):
        documents = ["documento de exemplo"]
    with monitor.step("generating_answer", "Gerando resposta"):
        answer = f"Resposta construída com {len(documents)} documento(s)."
    monitor.complete()
    return {"request_id": monitor.request_id, "answer": answer}


if __name__ == "__main__":
    print(process_question("chat-demo", "user-demo", "message-demo"))
