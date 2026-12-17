# Monitor Orchestrator

API REST em Python/FastAPI e SDK incorporável ao Orchestrator. Cada chat possui um arquivo
`<chat_id>.log` UTF-8 em JSON Lines; cada pergunta/processamento possui seu próprio `request_id`.
Os endpoints leem esses arquivos, sem PostgreSQL, Redis ou dependência do n8n.

## Executar no Windows

Requer Python 3.12+ e uv (ou pip). Na pasta deste projeto:

```powershell
uv sync --python 3.12
Copy-Item .env.example .env
uv run uvicorn monitor_orchestrator.main:app --host 127.0.0.1 --port 8050
```

- Swagger: http://127.0.0.1:8050/docs
- ReDoc: http://127.0.0.1:8050/redoc
- OpenAPI: http://127.0.0.1:8050/openapi.json
- Saúde: http://127.0.0.1:8050/health

Alternativa pip: `python -m pip install -e .`, seguido pelo comando uvicorn acima sem `uv run`.
Para executar os testes: `uv run pytest`. Para lint: `uv run ruff check .`.

## Incorporar no Orchestrator

Instale este pacote no ambiente do Orchestrator (durante desenvolvimento pode usar
`pip install -e C:/dev/github-labinfo/monitor-orchestrator`). Na implantação, construa um wheel
com `uv build` e instale o wheel na imagem do Orchestrator.

```python
from monitor_orchestrator import ProcessingLogger

monitor = ProcessingLogger(
    chat_id=chat_id,
    user_id=user_id,
    message_id=assistant_message_id,
    request_id=request_id,  # gerado pelo n8n antes de chamar o Orchestrator
    log_dir="/data/processing",
)
monitor.start("Pergunta recebida")
try:
    monitor.progress("search", "Buscando documentos relevantes")
    # ... busca real ...
    monitor.progress("model", "Gerando resposta")
    # ... chamada real ao modelo ...
except Exception:
    monitor.fail("Não foi possível gerar a resposta")
    raise
else:
    monitor.complete("Resposta concluída")
```

Métodos: `start`, `progress`, `complete`, `fail`, `cancel` e contexto `step`.
O exemplo completo está em `examples/orchestrator_integration.py` e pode ser executado com
`uv run python examples/orchestrator_integration.py`.

`step` registra o início/fim e duração de uma etapa; em exceção, registra falha terminal e
relança a exceção. Não chame `fail` novamente no mesmo tratamento quando usar `step`.
Cada tentativa/reprocessamento deve usar um NOVO `request_id`. Após complete/fail/cancel,
a requisição não aceita novos eventos. Um ID de requisição não pode mudar de chat/usuário/mensagem.

Os IDs têm de 1 a 128 caracteres: letras, números, hífen ou underscore; nomes reservados
do Windows não são permitidos. Os nomes dos arquivos usam o chat_id exatamente, com extensão .log.
O `message_id` deve apontar para a mensagem do assistente que receberá os status no Open WebUI.

O SDK grava diretamente e não faz chamadas HTTP. Para API e Orchestrator em containers diferentes,
monte o MESMO volume no mesmo caminho de ambos. O compose deste projeto define um volume
`processing_logs`, com nome Docker `monitor_orchestrator_logs`; o container do Orchestrator
também deve montá-lo em `/data/processing`, com permissão para o UID/GID 10001. Discos locais distintos não
compartilham o histórico. Em funções `async`, execute gravações com `asyncio.to_thread` para
não bloquear o event loop durante I/O/espera de lock.

## Rotas REST

| Método | Rota | Uso |
|---|---|---|
| GET | `/health` | Saúde básica do processo |
| POST | `/events` | Registrar um evento via HTTP, alternativa ao SDK local |
| GET | `/requests/{request_id}/progress` | Último estado e contagem de eventos da requisição |
| GET | `/chats/{chat_id}/events?after=0&limit=100` | Histórico do chat, com filtro opcional request_id |
| GET | `/progress-events?after=0&limit=100` | Feed global ordenado por cursor |
| GET | `/progress-events?consumer_id=n8n` | Feed a partir da confirmação salva do consumidor |
| POST | `/progress-events/ack` | Confirmação cumulativa de consumo |
| GET | `/consumers/{consumer_id}` | Cursor confirmado do consumidor |

Exemplo de POST /events:

```json
{
  "chat_id": "chat-demo",
  "request_id": "request-demo",
  "user_id": "user-demo",
  "message_id": "message-demo",
  "state": "running",
  "stage": "search",
  "description": "Buscando documentos relevantes",
  "metadata": {"documents_count": 3}
}
```

A resposta acrescenta `event_id`, `cursor` global, `sequence` por requisição e `created_at` UTC.
Estados: `running`, `completed`, `failed`, `cancelled`. O limite de cada evento é 64 KiB.
As descrições devem ser adequadas ao usuário. Mantenha perguntas, documentos, tokens e
exceções técnicas fora delas. `metadata` também é retornado pela API: envie somente dados necessários.

## Consumo pelo novo workflow n8n

1. GET `/progress-events?consumer_id=n8n&limit=100` com X-API-Key, se configurado.
2. Para cada evento, insira a notificação no PostgreSQL. Use `event_id` como chave única
   (`INSERT ... ON CONFLICT DO NOTHING`) para tornar as repetições inofensivas.
3. Depois de TODOS os eventos da página serem persistidos, POST `/progress-events/ack`:

```json
{"consumer_id": "n8n", "cursor": 100}
```

Use como cursor o `next_cursor` retornado, não o tamanho da página nem um número calculado.
Se `has_more=true`, leia a página seguinte. O GET nunca marca eventos como entregues.
Quando você passa `after`, ele prevalece sobre o cursor do consumidor, permitindo replay.
Se a inserção falhar, não confirme a página. O próximo ciclo relê a página e a chave única evita
duplicar notificações. A confirmação do monitor significa "copiado para a fila PostgreSQL",
não "entregue ao Open WebUI"; a entrega continua sob responsabilidade do workflow existente.

Use apenas uma execução ativa por consumer_id (configure concorrência no n8n). Esta API não
reserva/claim eventos para consumidores paralelos; o ack é cumulativo e poderia pular pendências
se duas execuções confirmassem fora de ordem. POST /events não possui chave de idempotência:
uma repetição desse POST gera outro evento. Para retries, controle a produção na integração.

O workflow atual de notificações ainda precisará suportar o tipo `status` e mensagens em
processamento, pois hoje modifica o conteúdo de mensagens concluídas. Este projeto não altera
o n8n nem o banco existente.

## Teste de cinco minutos pelo Swagger

Abra `/docs`, clique em **Authorize** e informe MONITOR_API_KEY. Em **Demonstração**,
execute `POST /demo/process` com:

```json
{"chat_id": "chat-teste", "user_id": "user-teste", "message_id": "message-teste"}
```

A resposta HTTP 202 é imediata e retorna um novo request_id, progress_path e events_path.
O teste grava o início imediatamente, uma atualização aos minutos 1, 2, 3, 4 e a conclusão
ao minuto 5. Todos os eventos têm `metadata.is_test=true`. Nenhum serviço externo é chamado.

Em outra aba de `/docs`, autorize novamente se necessário e use:

- GET `/requests/{request_id}/progress`: estado e última mensagem; execute novamente para atualizar.
- GET `/chats/{chat_id}/events`: histórico; filtre pelo request_id retornado para ver só esse teste.

Os links da resposta são caminhos de API: abrir direto na barra do navegador não envia
X-API-Key. Consulte pelo Swagger ou por um cliente HTTP autenticado. Não coloque a chave na URL.
Não há atualização automática da aba: clique em Execute a cada consulta.

O processamento roda em segundo plano, mantendo as consultas disponíveis. A tarefa é local
ao processo: um encerramento normal registra cancelamento; uma queda abrupta pode deixar
o último estado como running. O teste não é retomado após reiniciar o container. O histórico
já gravado permanece no volume. Não use esta rota como executor de tarefas de produção.

## Configuração e implantação

| Variável | Padrão | Finalidade |
|---|---|---|
| `MONITOR_LOG_DIR` | `./data/processing` | Diretório compartilhado dos eventos |
| `MONITOR_LOG_LEVEL` | `INFO` | Log operacional estruturado |
| `MONITOR_API_KEY` | vazio | Quando preenchida, exige X-API-Key nas rotas de dados |

Use uma chave no serviço interno e não exponha essa API diretamente aos usuários: a chave é
de serviço e dá acesso ao histórico completo, não representa autorização por usuário.
Os endpoints de documentação e health são públicos. Não há gravação de credenciais em logs.

Para implantação pelo GitHub no EasyPanel/Sabidona, siga [o guia de implantação](docs/easypanel.md).
O `compose.yaml` faz build pelo Dockerfile e expõe somente a porta interna 8050.
Configure o domínio/HTTPS no EasyPanel, direcionando para `monitor-orchestrator:8050`.
No ambiente do serviço, preencha `MONITOR_API_KEY`; ela é obrigatória no Compose.

Para testar o container localmente, preencha a chave no `.env` e execute:

```powershell
docker compose -f compose.yaml -f compose.local.yaml up --build -d
```

O override local publica `127.0.0.1:8050`. Não use esse override no EasyPanel.
O healthcheck da imagem consulta `/health`; o serviço usa UID/GID 10001 e um worker.
As dependências de execução são instaladas com versões e hashes de `requirements.lock`,
exportado de `uv.lock`. Para atualizar após alterar as dependências:

```powershell
uv lock
uv export --locked --no-dev --no-emit-project --output-file requirements.lock
```

Os logs operacionais vão para stdout em JSON via structlog/logging; os eventos de processamento
vão exclusivamente para os arquivos por chat.

## Concorrência, recuperação e limites

Todos os escritores e leitores usam o mesmo lock de arquivo via portalocker. Isso suporta múltiplos
processos na mesma máquina/volume com semântica de locks compatível. Não presuma funcionamento
distribuído entre hosts ou em qualquer NFS. A sequência global é reservada atomicamente antes do
append; lacunas após quedas são permitidas. Cada evento é confirmado com flush/fsync.
Uma última linha sem newline é ignorada e reparada na próxima gravação daquele chat. Linhas
completas inválidas geram erro explícito; não são descartadas silenciosamente.

Esta primeira implementação prioriza arquivos como fonte única: feed, busca por requisição e
validação de escrita percorrem o histórico sob lock. O custo cresce com o volume. Para muitos
chats/eventos, acrescente índice persistente ou migre o armazenamento, mantendo o contrato HTTP.
Não há expiração/rotação automática: ela poderia apagar eventos ainda não consumidos. Faça backup
do diretório completo, incluindo os arquivos ocultos de sequência e cursores, com os escritores
parados. Falhas de disco/lock são propagadas ao chamador; a integração decide se pode seguir sem
acompanhamento. Não faça cópias independentes dos arquivos ocultos nem edite os logs manualmente.
