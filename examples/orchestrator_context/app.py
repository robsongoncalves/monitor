"""API demonstrativa; não importa nem altera a aplicação de produção."""

import logging
import os
from time import perf_counter

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from monitor import monitor, request_context
from monitor.models import Identifier

from .tasks import AnswerTasks

app = FastAPI(title="Exemplo Orchestrator com contexto do Monitor")
logger = logging.getLogger(__name__)


class RAGRequest(BaseModel):
    """Recorte do contrato real com os campos de correlação acrescentados."""

    chat_id: Identifier
    user_id: Identifier
    message_id: Identifier
    request_id: Identifier | None = Field(
        default=None,
        description="Opcional: omitido ou null gera um UUID por execução, retornado na resposta.",
    )
    user_query: str = Field(min_length=1)
    retrieval_query: str = ""
    attached_context: str = ""
    model: str = "modelo-demo"


@app.post("/generate_answer/", tags=["rag"])
def generate_answer(request: RAGRequest):
    # Assim como a rota real consultada, esta função é síncrona (def).
    # A instância nasce aqui, dentro da execução da rota, não em uma dependência separada.
    with request_context(
        chat_id=request.chat_id,
        user_id=request.user_id,
        message_id=request.message_id,
        request_id=request.request_id,
        log_dir=os.environ["MONITOR_LOG_DIR"],
    ):
        monitor.start("Pergunta recebida", application="orchestrator", is_demo=True)
        try:
            start = perf_counter()
            tasks = AnswerTasks()  # Não recebe monitor nem IDs; recupera o contexto nas chamadas.
            context, documents = tasks.retrieve_context(
                request.retrieval_query or request.user_query, request.attached_context
            )
            prompt = tasks.build_prompt(request.user_query, context)
            answer, token_usage = tasks.invoke_model(prompt, request.model)
            monitor.progress("prepare_response", "Preparando a resposta final")
            output = {
                "request_id": monitor.request_id,
                "question": request.user_query,
                "context": context,
                "response": answer,
                "documents": documents,
                "token_usage": token_usage,
                "execution_time_total_seconds": round(perf_counter() - start, 4),
            }
        except Exception as exc:
            logger.exception("Falha ao gerar resposta")
            monitor.fail("Não foi possível gerar a resposta")
            raise HTTPException(status_code=500, detail="Falha ao gerar resposta") from exc
        else:
            monitor.complete("Resposta concluída")
            return output
