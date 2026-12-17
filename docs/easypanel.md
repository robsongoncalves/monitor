# Implantar na Sabidona pelo EasyPanel

## Configuração do serviço

Crie um serviço do tipo **Compose** no projeto apropriado do EasyPanel.
Use a origem Git com estes valores:

| Campo | Valor |
|---|---|
| Repository URL | `https://github.com/robsongoncalves/monitor-orchestrator.git` |
| Branch | `main` |
| Build Path | `/` |
| Docker Compose File | `compose.yaml` |
| Serviço interno para domínio | `monitor-orchestrator` |
| Porta do container | `8050` |
| Protocolo interno | HTTP |

Se o repositório for privado, autorize a integração GitHub ou adicione a deploy key
de leitura fornecida pelo EasyPanel ao repositório.

No editor de ambiente do Compose, configure:

```dotenv
MONITOR_API_KEY=<chave-aleatoria-gerada-por-voce>
MONITOR_LOG_LEVEL=INFO
MONITOR_VOLUME_NAME=monitor_orchestrator_logs
```

Substitua o placeholder da chave antes do deploy. Para gerar uma chave localmente:

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Ative **Create .env file**, caso essa opção exista na versão do painel, para que as
variáveis sejam usadas na interpolação do Compose. Não é necessário definir MONITOR_LOG_DIR
no painel: o Compose usa `/data/processing` dentro do container.

Clique em **Deploy**. O EasyPanel fará `docker compose up --build -d`.
O Dockerfile compila o pacote em um estágio separado e instala as dependências fixadas.
Não há `container_name` nem porta publicada no host para evitar conflitos na Sabidona.

## Domínio, Swagger e n8n

Adicione um domínio pelo EasyPanel e escolha o serviço interno `monitor-orchestrator`,
porta `8050`, protocolo HTTP. O HTTPS externo fica a cargo do painel.
Use a URL efetivamente gerada pelo EasyPanel:

- `<URL_DO_MONITOR>/health`: deve retornar `{"status":"ok"}`.
- `<URL_DO_MONITOR>/docs`: Swagger; use Authorize para informar X-API-Key.
- `<URL_DO_MONITOR>/progress-events?consumer_id=n8n&limit=100`: feed do n8n.

No HTTP Request do n8n, envie o header `X-API-Key` usando uma credencial Header Auth.
O uso da URL HTTPS do domínio funciona sem assumir que serviços Compose distintos
compartilham a mesma rede Docker. Se preferir comunicação por DNS interno, conecte ambos
à mesma rede e use o alias real registrado nessa rede. O nome Compose sozinho não garante
acesso entre stacks diferentes; não use localhost no n8n para acessar este serviço.

O healthcheck está no Dockerfile. Apenas o processo e o endpoint básico são verificados;
a escrita do volume e o fluxo completo devem ser validados no primeiro teste de integração.

## Volume compartilhado com o Orchestrator

Os eventos são arquivos. Para usar `ProcessingLogger` diretamente no Orchestrator,
ambos os containers precisam montar **o mesmo volume Docker na mesma Sabidona**.
O nome padrão no host é `monitor_orchestrator_logs`, independente do nome do projeto Compose.
Defina MONITOR_VOLUME_NAME antes do primeiro deploy e mantenha esse valor nos redeploys.

Em um Compose separado do Orchestrator, a configuração equivalente é:

```yaml
services:
  orchestrator:
    # ... imagem, ambiente e demais configurações existentes ...
    volumes:
      - processing_logs:/data/processing

volumes:
  processing_logs:
    external: true
    name: monitor_orchestrator_logs
```

Suba o monitor primeiro para criar o volume. Em serviço App, configure no painel o
mesmo volume nomeado e o caminho `/data/processing`, se a versão do EasyPanel suportar
essa seleção. O processo escritor deve ter permissão de escrita no volume: a imagem do
monitor usa UID/GID **10001**. Configure o Orchestrator para um usuário compatível.
Um volume existente com outro proprietário exige ajustar suas permissões no host.

Instale o SDK no ambiente do Orchestrator. Configure o `log_dir` da classe como
`/data/processing`. Ter a API no ar, sem o Orchestrator escrevendo eventos nesse volume,
resultará em um feed vazio. Alternativamente, o Orchestrator pode enviar eventos por
POST `/events`, com X-API-Key, sem montar o volume.

Mantenha uma instância deste monitor na Sabidona. Os locks dependem de filesystem
compartilhado compatível; este projeto não usa coordenação distribuída entre hosts.

## Persistência e atualização

Redeploys preservam o volume nomeado. Faça backup do volume completo, incluindo arquivos
ocultos de sequência e cursores. A rotação de logs do Docker limita somente stdout/stderr,
não remove os arquivos de acompanhamento do volume.

Não renomeie o volume para atualizar a aplicação. Não execute `docker compose down -v`
se quiser preservar o histórico. Para atualizar o código, envie as alterações ao branch
configurado e clique em Deploy no EasyPanel.

Documentação de referência: https://easypanel.io/docs/services/compose
