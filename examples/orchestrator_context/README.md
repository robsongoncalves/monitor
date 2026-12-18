# Rota generate_answer com contexto por requisição

Exemplo independente inspirado na rota síncrona `/generate_answer/` de
`release-2-rag-orchestrator/src/services/orchestrator_service.py`, consultada no projeto
Orchestrator. Este exemplo fica no Monitor: não altera nem importa a aplicação de produção.
As operações de Qdrant e LLM são demonstrativas, sem chamadas externas.

- [app.py](app.py): recebe os identificadores, abre o contexto, inicia e encerra o monitor.
- [tasks.py](tasks.py): classe `AnswerTasks` que chama `monitor.progress` nas várias etapas,
  sem receber monitor, chat_id, user_id ou message_id na assinatura dos métodos.

## Executar

Na raiz do repositório Monitor, com Python >=3.12:

```bash
uv sync
export MONITOR_LOG_DIR=/caminho/absoluto/monitor/data/processing
uv run uvicorn examples.orchestrator_context.app:app --host 127.0.0.1 --port 8011
```

No PowerShell, configure a variável com `$env:MONITOR_LOG_DIR = 'C:/caminho/monitor/data/processing'`.
O diretório precisa ser o mesmo lido pelo serviço Monitor na porta 8010.
O exemplo roda em 8011 para não disputar a porta do monitor.

```bash
curl -X POST http://127.0.0.1:8011/generate_answer/ \
  -H 'Content-Type: application/json' \
  -d '{"chat_id":"chat-exemplo","user_id":"usuario-exemplo","message_id":"mensagem-exemplo","user_query":"Qual o papel do gene FMR1?"}'
```

O corpo recebe `chat_id`, `message_id`, `user_id` e os campos da pergunta.
`request_id` é opcional: omitido ou `null`, o SDK gera um UUID uma única vez na entrada
da execução. Se informado, o valor é preservado. Todas as tarefas e eventos usam esse ID.
Mesmo com chat, mensagem e usuário iguais, duas chamadas sem request_id geram execuções distintas.
Uma string vazia não é um ID válido.

A resposta inclui o identificador efetivamente usado:

```json
{
  "request_id": "UUID-gerado-ou-ID-informado",
  "question": "Qual o papel do gene FMR1?",
  "response": "Resposta demonstrativa; nenhum modelo foi chamado."
}
```

Acima está um recorte da resposta; os demais campos do exemplo continuam presentes.
O trecho completo instrumentado também inclui request_id no retorno e no JSON salvo.
 Consulte esse ID em
`GET http://127.0.0.1:8010/requests/<request_id>/progress`. O arquivo de eventos é
`<MONITOR_LOG_DIR>/chat-exemplo.log`. Cada nova execução deve usar novo request_id.

## Aplicar à rota real do Orchestrator

1. Instale o pacote Monitor na venv do Orchestrator. Configure o diretório compartilhado.
2. Acrescente `chat_id`, `user_id`, `message_id` e, opcionalmente, `request_id` ao `RAGRequest`
   real, como em app.py. O chamador deve enviá-los no corpo JSON; use a mensagem do assistente.
   O contrato consultado ainda não contém esses campos. Acrescentá-los como obrigatórios exige
   atualizar os clientes existentes, inclusive o n8n.
3. Abra `request_context(...)` dentro de `generate_answer` com esses campos. Coloque todo o
   processamento dentro do bloco e mantenha a rota como dona de start/complete/fail.
4. Nos módulos das classes internas, importe `from monitor import monitor`. Registre
   `monitor.progress(...)` antes/depois das operações reais sem alterar suas assinaturas.
5. Preserve a recuperação, prompts, anexos, configuração de modelo, métricas e resposta reais.
   Os corpos simplificados deste exemplo não substituem essas regras de produção.

| Etapa no exemplo | Operação existente no Orchestrator |
|---|---|
| context_retrieval | retrieve_qdrant_context / retrieve_qdrant_context_multi |
| build_prompt | _build_prompt_with_context |
| llm_create | _create_llm |
| llm_invoke | _invoke_model |
| prepare_response | Montagem do retorno e, se mantida, persistência de responses_json |

O modelo do exemplo é um recorte: `attached_context` é uma string demonstrativa; o contrato
real aceita uma lista de anexos e contém outros campos que devem ser preservados.
Não registre o conteúdo da pergunta, anexos, prompts ou exceções técnicas nos eventos públicos.

## Concorrência e encerramento

`monitor` é um acesso ao contexto, não uma instância global compartilhada. Chamadas concorrentes
da rota têm instâncias diferentes. O bloco restaura o contexto em sucesso ou erro; não registra
um encerramento por conta própria. As tarefas internas deste exemplo não usam `step`, pois esse
método já registra falha terminal em erro e duplicaria o `fail` da rota.

O SDK grava de forma síncrona, apropriada à rota `def` consultada. Em rotas async, execute as
gravações por `asyncio.to_thread` e aguarde todas as tarefas antes de complete. Não assuma
propagação automática para threads manuais, processos, filas ou outros serviços.
Falhas de armazenamento são propagadas, inclusive no registro de fail: decida na aplicação
como tratá-las se o acompanhamento precisar ser opcional.

## Trecho completo da rota enviada

[generate_answer_instrumented.py.txt](generate_answer_instrumented.py.txt) contém a rota
completa enviada pelo usuário, com contexto e eventos acrescentados. É um trecho para incorporar
ao módulo real, não um servidor independente: depende dos imports, RAGRequest, helpers,
constantes e app.state já existentes no Orchestrator. A extensão .txt evita tratá-lo como
um módulo executável isolado. A sintaxe Python foi validada.

Antes de usar, acrescente ao RAGRequest real estes campos:

```python
from monitor.models import Identifier

# Dentro de class RAGRequest(BaseModel):
chat_id: Identifier
user_id: Identifier
message_id: Identifier
request_id: Identifier | None = None
```

O trecho mantém os dois caminhos de recuperação, anexos, métricas, retorno e gravação JSON.
Os novos IDs são excluídos de llm_config. A instância é criada apenas na rota; classes internas
podem importar monitor, como mostrado em tasks.py. O contexto não passa pela assinatura.
O tratamento de erros e a política de falha de armazenamento do código original continuam
precisando de revisão da aplicação: um erro ao gravar fail pode substituir a exceção original.
O corpo HTTP de erro original foi preservado; sua revisão de exposição de detalhes é separada.
Não execute este trecho como substituto do servidor inteiro nem o copie antes de atualizar os clientes.
