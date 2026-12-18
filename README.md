# Monitor de processamentos

API REST FastAPI e SDK Python para acompanhar processamentos de qualquer aplicação,
como APIs, tarefas em lote, importadores ou o Orchestrator. Cada contexto possui um arquivo
`<chat_id>.log` UTF-8 em JSON Lines; cada processamento tem seu próprio `request_id`.
As rotas leem esses arquivos para devolver estado e histórico.

**Implantação principal:** compute node do Santos Dumont na porta **8010**, acessado pelo
n8n na Sabidona via túnel SSH. Não há chave de API nem autenticação nas rotas.
Qualquer cliente que alcançar essa porta pode ler/gravar eventos; mantenha acesso restrito
à rede do serviço/túnel, sem publicar a API na Internet.

## Arquitetura

![Arquitetura do Monitor: aplicação monitorada com SDK, arquivos de eventos, API na porta 8010, fluxos n8n, PostgreSQL e Open WebUI](docs/images/arquitetura-monitor.png)

## Executar no Santos Dumont

Consulte [o guia de implantação](docs/santos-dumont.md). No login com acesso ao GitHub:

```bash
cd /prj/pcmrnbio2/sabia.pcmrnbio2/github
git clone https://github.com/robsongoncalves/monitor.git
cd monitor
bash deploy_sdumont.sh --update-only
```

No compute node já alocado:

```bash
cd /prj/pcmrnbio2/sabia.pcmrnbio2/github/monitor
bash deploy_sdumont.sh --no-pull --port 8010
```

Os scripts detectam Python >=3.12, aceitam `PYTHON_BIN=/caminho/python3`, criam uma venv
por arquitetura/versão e verificam dependências. O monitor tem seu próprio ambiente Python.

```bash
bash deploy_sdumont.sh --status --port 8010
bash deploy_sdumont.sh --stop --port 8010
# Alternativa em foreground dentro da alocação:
bash scripts/sdumont/start_monitor.sh
```

Execução local no Windows:

```powershell
uv sync --python 3.12
uv run uvicorn monitor.main:app --host 127.0.0.1 --port 8010
```

Swagger: `/docs`; ReDoc: `/redoc`; OpenAPI: `/openapi.json`; saúde: `/health`.
Testes: `uv run python -m pytest`. Lint: `uv run ruff check .`.

## Integração com aplicações externas

O monitor armazena e consulta eventos; ele não descobre automaticamente as etapas de outra
aplicação nem lê seus logs comuns. **A aplicação produtora precisa registrar os eventos durante
seu próprio processamento.** Há duas formas:

| Forma | O que implementar na aplicação externa | Acesso ao diretório |
|---|---|---|
| SDK Python | Instalar este pacote e chamar `ProcessingLogger` em cada etapa | Aplicação e monitor acessam os mesmos arquivos, com permissão de escrita e locks compatíveis |
| API REST | Enviar JSON para `POST /events` em cada etapa, usando qualquer linguagem | Só o monitor precisa acessar o diretório; a aplicação precisa alcançar a API |

O pacote Python e o repositório se chamam `monitor`. Não existe dependência de um Orchestrator ou do n8n.

### SDK Python: gravação direta no diretório do monitor

1. No **ambiente Python da aplicação externa** (Python >=3.12), instale o pacote:

   ```bash
   python -m pip install /caminho/monitor
   # Alternativa: instalar o arquivo .whl produzido por uv build neste repositório.
   ```

2. Configure o monitor para ler um diretório absoluto, por exemplo
   `MONITOR_LOG_DIR=/srv/monitor/events`. Na aplicação externa, passe esse mesmo diretório
   como `log_dir`. Se usar containers/montagens, os caminhos podem ser diferentes, mas devem
   apontar para os **mesmos arquivos físicos**. Apenas copiar o SDK não compartilha os eventos.
   O usuário do processo precisa criar/gravar arquivos nesse diretório. Para máquinas/nodes
   distintos, prefira a API; escrita compartilhada exige validar os locks no filesystem real.

3. No código da aplicação, crie um `ProcessingLogger` **por execução**, registre início,
   etapas e um encerramento. Não escreva JSONL manualmente: o SDK cuida de locks,
   IDs de evento, sequência e cursor global usados pela API.

Exemplo completo para adaptar à função que realiza seu processamento:

```python
import os
from uuid import uuid4

from monitor import ProcessingLogger


def executar_tarefa():
    monitor = ProcessingLogger(
        chat_id="importador-lote-42",
        user_id="servico-importador",
        message_id="tarefa-42",
        request_id=str(uuid4()),
        log_dir=os.environ["MONITOR_LOG_DIR"],  # /srv/monitor/events
    )
    monitor.start("Importação iniciada", application="importador")
    try:
        monitor.progress("reading", "Lendo arquivos")
        # Coloque aqui a leitura real da sua aplicação.
        monitor.progress("saving", "Salvando resultados")
        # Coloque aqui a gravação real da sua aplicação.
    except Exception:
        monitor.fail("Não foi possível concluir a importação")
        raise
    else:
        monitor.complete("Importação concluída")
    return monitor.request_id
```

Configure `MONITOR_LOG_DIR` também no ambiente que executa esse exemplo. O SDK não carrega
`.env` nem lê essa variável automaticamente: o exemplo a lê e passa ao construtor.
Se `log_dir` for omitido, o SDK usa `./data/processing` relativo ao diretório atual da aplicação,
o que pode gravar fora do diretório lido pelo monitor.

Ao chamar `start`, o arquivo `/srv/monitor/events/importador-lote-42.log` recebe o primeiro evento.
Não é necessário iniciar o servidor HTTP dentro da aplicação externa. Inicie o monitor
separadamente com o mesmo armazenamento e consulte `/requests/<request_id>/progress`
ou `/chats/importador-lote-42/events` para conferir os registros.

### Identificadores e métodos do SDK

Os campos abaixo continuam obrigatórios, inclusive para aplicações sem chat:

| Campo | Em aplicações de chat | Em outras aplicações |
|---|---|---|
| `chat_id` | Conversa | Contexto/lote que agrupa execuções; define o nome do arquivo |
| `request_id` | Execução da pergunta | ID único de cada execução/tentativa; o SDK gera UUID se omitido |
| `user_id` | Usuário | Usuário ou identidade do serviço que iniciou a tarefa |
| `message_id` | Mensagem acompanhada | ID da tarefa/operação no sistema de origem |

Para notificações em chat, use o ID da mensagem do assistente. Em aplicações diferentes,
esses campos são apenas identificadores de correlação; não é necessário existir um chat.
Use IDs com prefixo por aplicação para evitar colisões quando vários sistemas compartilham
o monitor. `metadata.application` identifica a origem para os consumidores, mas não cria
isolamento de arquivos nem controle de acesso.

Métodos: `start`, `progress(stage, description)`, `complete`, `fail`, `cancel` e contexto `step`.
Os métodos retornam o evento persistido e aceitam metadados adicionais (exceto `step`).
`step` registra início/fim e duração; em exceção, registra falha terminal e relança.
Não chame `fail` novamente no mesmo tratamento se usar `step`.
Após `complete`/`fail`/`cancel`, não são aceitos novos eventos na execução.
Um `request_id` não pode mudar de contexto/usuário/mensagem; cada nova tentativa usa outro ID.
IDs têm 1 a 128 caracteres, começam com letra ou número e permitem hífen e underscore;
nomes reservados do sistema operacional são rejeitados.

Em funções async, execute as chamadas do SDK com `await asyncio.to_thread(...)` para não
bloquear o event loop. Falhas de escrita são propagadas: a aplicação decide como tratá-las.
O exemplo executável está em [examples/application_integration.py](examples/application_integration.py).

### Contexto por requisição: acesso sem passar o objeto

Use `request_context` dentro da rota para criar uma instância por execução. Em outros módulos,
importe `monitor` e chame seus métodos sem acrescentar parâmetros às funções:

```python
from monitor import monitor, request_context

# Dentro da rota, com os IDs recebidos na requisição:
with request_context(chat_id=chat_id, user_id=user_id, message_id=message_id,
                     log_dir=os.environ["MONITOR_LOG_DIR"]):
    monitor.start("Processamento iniciado")
    try:
        resultado = MinhaClasse().executar()  # A classe também importa monitor.
    except Exception:
        monitor.fail("Não foi possível concluir o processamento")
        raise
    else:
        monitor.complete("Processamento concluído")
```

O SDK usa `ContextVar`: o acesso importado resolve a instância da execução atual em cada
chamada. `get_current_monitor()` retorna essa instância explicitamente, quando necessário.
Fora do contexto, chamar os métodos gera `RuntimeError`. O bloco restaura o contexto anterior
mesmo com erro; não emite eventos nem encerra a execução automaticamente.

Crie o contexto dentro do corpo da rota, inclusive em rotas FastAPI síncronas (`def`), e
aguarde todas as tarefas antes de encerrá-lo. `asyncio.create_task` herda o contexto e
`asyncio.to_thread` o propaga; em rotas async, use `await asyncio.to_thread(monitor.progress, ... )`
para gravações não bloquearem o event loop. Este SDK não fornece métodos `aprogress` etc.
Threads manuais exigem `contextvars.copy_context().run`; cada submissão precisa de sua própria
cópia. Filas, outros processos e serviços precisam receber os IDs e abrir outro contexto.
Não guarde a instância atual em atributos de serviços globais nem deixe tarefas em background
usarem uma execução já encerrada. Falhas de gravação continuam sendo propagadas ao chamador.

Veja o [exemplo prático da rota generate_answer do Orchestrator](examples/orchestrator_context/README.md):
rota com chat_id/user_id/message_id e uma classe separada que registra eventos sem receber o monitor.
O SDK permanece genérico e o uso direto de `ProcessingLogger` continua funcionando.

### API REST: aplicações sem diretório compartilhado

Não precisa instalar o SDK. Envie os mesmos IDs em todos os eventos de uma execução.
O monitor grava no próprio `MONITOR_LOG_DIR`, usando as mesmas regras do SDK:

```bash
curl -X POST http://127.0.0.1:8010/events \
  -H 'Content-Type: application/json' \
  -d '{"chat_id":"importador-lote-42","request_id":"execucao-42","user_id":"servico-importador","message_id":"tarefa-42","state":"running","stage":"reading","description":"Lendo arquivos","metadata":{"application":"importador"}}'
```

Troque o endereço pelo host/túnel acessível pela aplicação. Envie novos eventos `running`
conforme as etapas avançam e finalize com `completed`, `failed` ou `cancelled`.
A API gera event_id, cursor, sequência e horário. Repetir um POST cria outro evento:
a ingestão não tem deduplicação automática. Nenhuma chave de API é exigida.

## Rotas

| Método | Rota | Uso |
|---|---|---|
| GET | `/health` | Saúde básica do processo |
| POST | `/events` | Registrar evento |
| POST | `/demo/process` | Iniciar teste de cinco minutos |
| GET | `/requests/{request_id}/progress` | Último estado e contagem de eventos |
| GET | `/chats/{chat_id}/events?after=0&limit=100` | Histórico; filtro opcional request_id |
| GET | `/progress-events?after=0&limit=100` | Feed global ordenado por cursor |
| GET | `/progress-events?consumer_id=meu-consumidor` | Feed a partir da confirmação salva |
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

## Atualizar uma instalação anterior ao nome monitor

O import passa a ser `from monitor import ProcessingLogger` e o comando da API passa a ser
`uvicorn monitor.main:app`. Reinstale o pacote no ambiente das aplicações que usam o SDK.
Atualize o remote com `git remote set-url origin https://github.com/robsongoncalves/monitor.git`.
A pasta do checkout existente pode manter o nome antigo; os scripts inferem seu diretório.
Mantenha `MONITOR_LOG_DIR` apontando para os eventos existentes, inclusive se renomear a pasta.

Em instalações Docker anteriores, mantenha `MONITOR_VOLUME_NAME=monitor_orchestrator_logs`
para reutilizar o volume existente. O novo serviço Compose se chama `monitor`: pare o serviço
antigo antes de subir o novo na mesma porta. Não exclua os volumes de eventos.
