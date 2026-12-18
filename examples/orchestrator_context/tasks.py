"""Substitua os corpos demonstrativos pelas operações reais do Orchestrator."""

from monitor import monitor


class AnswerTasks:
    """Nenhum método recebe monitor ou identificadores de acompanhamento."""

    def retrieve_context(self, query: str, attached_context: str) -> tuple[str, list[str]]:
        monitor.progress("context_retrieval", "Buscando documentos relevantes")
        # Integração real: retrieve_qdrant_context ou retrieve_qdrant_context_multi.
        # Este exemplo não consulta Qdrant, embeddings ou outros serviços.
        documents = ["Documento demonstrativo"]
        context = f"Contexto demonstrativo para {query}. {attached_context}".strip()
        monitor.progress("context_retrieval", "Contexto recuperado", documents_count=len(documents))
        return context, documents

    def build_prompt(self, question: str, context: str) -> str:
        monitor.progress("build_prompt", "Preparando a pergunta com o contexto")
        # Integração real: _build_prompt_with_context.
        return f"Contexto: {context}\nPergunta: {question}"

    def invoke_model(self, prompt: str, model: str) -> tuple[str, dict]:
        monitor.progress("llm_create", "Preparando o modelo")
        # Integração real: _create_llm, depois _invoke_model.
        monitor.progress("llm_invoke", "Gerando a resposta")
        return "Resposta demonstrativa; nenhum modelo foi chamado.", {"is_demo": True}
