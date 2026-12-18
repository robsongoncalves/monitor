# Monitor Orchestrator

API REST FastAPI e SDK para acompanhar o Orchestrator. Cada chat possui um arquivo
`<chat_id>.log` UTF-8 em JSON Lines; cada processamento tem seu próprio `request_id`.
As rotas leem esses arquivos para devolver estado e histórico.

**Implantação principal:** compute node do Santos Dumont na porta **8010**, acessado pelo
n8n na Sabidona via túnel SSH. Não há chave de API nem autenticação nas rotas.
Qualquer cliente que alcançar essa porta pode ler/gravar eventos; mantenha acesso restrito
à rede do serviço/túnel, sem publicar a API na Internet.

## Executar no Santos Dumont

Consulte [o guia de implantação](docs/santos-dumont.md). No login com acesso ao GitHub:

```bash
cd /prj/pcmrnbio2/sabia.pcmrnbio2/github
git clone https://github.com/robsongoncalves/monitor-orchestrator.git
cd monitor-orchestrator
bash deploy_sdumont.sh --update-only
```

No compute node já alocado:

```bash
cd /prj/pcmrnbio2/sabia.pcmrnbio2/github/monitor-orchestrator
bash deploy_sdumont.sh --no-pull --port 8010
```

Os scripts detectam Python >=3.12, aceitam `PYTHON_BIN=/caminho/python3`, criam uma venv
por arquitetura/versão e verificam dependências. Não reutilizam a venv do Orchestrator.

```bash
bash deploy_sdumont.sh --status --port 8010
bash deploy_sdumont.sh --stop --port 8010
# Alternativa em foreground dentro da alocação:
bash scripts/sdumont/start_monitor.sh
```

Execução local no Windows:

```powershell
uv sync --python 3.12
uv run uvicorn monitor_orchestrator.main:app --host 127.0.0.1 --port 8010
```

Swagger: `/docs`; ReDoc: `/redoc`; OpenAPI: `/openapi.json`; saúde: `/health`.
Testes: `uv run python -m pytest`. Lint: `uv run ruff check .`.

## SDK para o Orchestrator

Instale o wheel gerado por `uv build`, ou use `pip install -e /caminho/monitor-orchestrator`
no ambiente do Orchestrator. A API e o SDK precisam acessar o mesmo diretório de eventos.

```python
from monitor_orchestrator import ProcessingLogger

monitor = ProcessingLogger(
    chat_id=chat_id,
    user_id=user_id,
    message_id=assistant_message_id,
    request_id=request_id,  # gerado pelo n8n antes de chamar o Orchestrator
    log_dir="/prj/pcmrnbio2/sabia.pcmrnbio2/github/monitor-orchestrator/data/processing",
)
monitor.start("Pergunta recebida")
try:
    monitor.progress("search", "Buscando documentos relevantes")
    # ... processamento real ...
    monitor.progress("model", "Gerando resposta")
    # ... chamada real ao modelo ...
except Exception:
    monitor.fail("Não foi possível gerar a resposta")
    raise
else:
    monitor.complete("Resposta concluída")
```

Métodos: `start`, `progress`, `complete`, `fail`, `cancel`, contexto `step`.
O exemplo executável está em `examples/orchestrator_integration.py`.
`step` registra início/fim e duração; em exceção, registra falha terminal e relança.
Não chame `fail` novamente no mesmo tratamento se usar `step`. Cada nova tentativa usa
outro request_id. Após complete/fail/cancel não são aceitos novos eventos na requisição.
Um request_id não pode mudar de chat/usuário/mensagem.

IDs têm 1 a 128 caracteres: letras, números, hífen ou underscore. O arquivo usa o chat_id
exatamente, com extensão .log. message_id deve apontar para a mensagem do assistente.
Em funções async, use `asyncio.to_thread` nas chamadas do SDK para não bloquear o event loop.
POST `/events` é uma alternativa à gravação direta pelo SDK.

## Rotas

| Método | Rota | Uso |
|---|---|---|
| GET | `/health` | Saúde básica do processo |
| POST | `/events` | Registrar evento |
| POST | `/demo/process` | Iniciar teste de cinco minutos |
| GET | `/requests/{request_id}/progress` | Último estado e contagem de eventos |
| GET | `/chats/{chat_id}/events?after=0&limit=100` | Histórico; filtro opcional request_id |
| GET | `/progress-events?after=0&limit=100` | Feed global ordenado por cursor |
| GET | `/progress-events?consumer_id=n8n` | Feed a partir da confirmação salva |
| POST | `/progress-events/ack` | Confirmação cumulativa |
| GET | `/consumers/{consumer_id}` | Cursor confirmado |

POST `/events`:

```json
{
  "chat_id": "chat-demo", "request_id": "request-demo", "user_id": "user-demo",
  "message_id": "message-demo", "state": "running", "stage": "search",
  "description": "Buscando documentos relevantes", "metadata": {"documents_count": 3}
}
```

A resposta acrescenta event_id, cursor global, sequence por requisição e created_at UTC.
Estados: running, completed, failed, cancelled. Limite por evento: 64 KiB.
Descrições e metadata aparecem na API: não inclua documentos, tokens ou exceções técnicas.

## Teste de cinco minutos

Execute POST `/demo/process` no Swagger, sem chave:

```json
{"chat_id": "chat-teste", "user_id": "user-teste", "message_id": "message-teste"}
```

Retorna 202 imediatamente com request_id, progress_path e events_path. O teste registra início,
atualizações nos minutos 1, 2, 3, 4 e conclusão no minuto 5. metadata.is_test=true em todos.
Nenhum serviço externo é chamado. Abra os caminhos retornados em outra aba e atualize para
consultar; não é preciso usar o Swagger para os GETs.
A demonstração roda na API: shutdown normal registra cancelamento; queda abrupta pode deixar
running. Ela não é retomada após reiniciar; os eventos já gravados permanecem.

## Consumo pelo novo workflow n8n

1. GET `/progress-events?consumer_id=n8n&limit=100` pela URL do túnel na Sabidona.
2. Grave os eventos na fila PostgreSQL com event_id como chave única
   (`INSERT ... ON CONFLICT DO NOTHING`).
3. Depois de TODOS os eventos da página persistirem, POST `/progress-events/ack`:

```json
{"consumer_id": "n8n", "cursor": 100}
```

Use next_cursor retornado, não o tamanho da página. has_more indica outra página.
GET não confirma entrega; after explícito permite replay. Se a gravação falhar, não confirme:
o próximo ciclo relê os eventos e a chave única evita duplicação. O ack significa "copiado
para a fila PostgreSQL", não "entregue ao Open WebUI".
Use uma execução ativa por consumer_id: não há claim para consumidores paralelos, e acks
fora de ordem podem pular pendências. POST /events não é idempotente; repeti-lo gera outro evento.
O entregador existente precisa suportar status e mensagens em processamento. Este projeto
não altera fluxos n8n nem o banco existente.

## Configuração e persistência

MONITOR_LOG_DIR define o diretório dos eventos; padrão da API: `./data/processing`.
O script do Santos Dumont usa `<projeto>/data/processing` por padrão.
MONITOR_LOG_LEVEL define o nível operacional; padrão INFO. MONITOR_API_KEY não é utilizado.
APP_HOST=0.0.0.0 e APP_PORT=8010 são parâmetros dos scripts.

Leitores/escritores usam um lock exclusivo portalocker. Use no mesmo node e filesystem
com locks compatíveis. `/prj` pode ser compartilhado: valide os locks reais antes de usar
processos em nodes diferentes; não presuma coordenação distribuída ou compatibilidade NFS.
Cursores podem ter lacunas após quedas. Os eventos usam flush/fsync. Uma última linha sem
newline é ignorada e reparada na próxima gravação. Linhas completas inválidas geram erro.
Feed, busca por requisição e validação de escrita percorrem o histórico sob lock; para grande
volume, acrescente índice persistente. Não há expiração dos eventos. Faça backup do diretório
completo, incluindo arquivos ocultos, com os escritores parados. Falhas de disco/lock são
propagadas ao chamador. Logs operacionais ficam separados dos eventos.

Docker permanece opcional para desenvolvimento local, também na porta 8010:

```bash
docker compose -f compose.yaml -f compose.local.yaml up --build -d
```

Dependências fixadas em requirements.lock, exportadas de uv.lock. Para atualizar:

```bash
uv lock
uv export --locked --no-dev --no-emit-project --output-file requirements.lock
```
