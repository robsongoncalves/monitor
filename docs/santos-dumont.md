# Santos Dumont + túnel na Sabidona

## Referência e ambiente

Scripts adaptados de `deploy_sdumont_release2.sh` e
`release-2-rag-orchestrator/scripts/sdumont/start_orchestrator_release2.sh` do projeto Orchestrator.
Consideram Python e módulos diferentes no login/compute node, incluindo o fallback
`python3/3.13.11_arm64` encontrado nos scripts existentes.

Requer Python >=3.12, sem CUDA, GPU, Docker, uv ou root. Execute num compute node dentro de
uma alocação válida. `nohup` não cria nem mantém uma alocação Slurm: ao terminar a alocação,
o cluster pode encerrar o serviço.

## 1. Atualizar no login

```bash
cd /prj/pcmrnbio2/sabia.pcmrnbio2/github
git clone https://github.com/robsongoncalves/monitor-orchestrator.git
cd monitor-orchestrator
bash deploy_sdumont.sh --update-only
```

O caminho segue a convenção do Orchestrator. Use outro diretório se necessário; PROJECT_ROOT
é inferido pelo repositório. Atualizações futuras: apenas `bash deploy_sdumont.sh --update-only`.
O pull é fast-forward e recusa alterações locais rastreadas; não faz reset nem apaga arquivos.

## 2. Iniciar no compute node alocado

```bash
cd /prj/pcmrnbio2/sabia.pcmrnbio2/github/monitor-orchestrator
bash deploy_sdumont.sh --no-pull --port 8010
```

Prepara a venv, verifica dependências, reinicia somente o monitor gerenciado neste node/porta e
aguarda o healthcheck. Valida comando, porta e diretório do PID antes de SIGTERM.
Não para o Orchestrator ou outros serviços. Para instalar sem iniciar:

```bash
bash scripts/sdumont/start_monitor.sh --install-only
```

Execução em foreground, dentro da alocação:

```bash
bash scripts/sdumont/start_monitor.sh
```

Escolha explícita de Python, se necessária:

```bash
module load python3/3.13.11_arm64
PYTHON_BIN="$(command -v python3)" bash deploy_sdumont.sh --no-pull --port 8010
```

Use esse módulo somente se compatível com o node atual. Os scripts tentam Python local
executável e depois os módulos do script de referência. Não instalam outro Python.
A venv padrão é `.venv-<arquitetura>-py<versão>`, por exemplo `.venv-aarch64-py3.13`.
Uma venv incompatível não é apagada: selecione outro VENV_DIR.

| Variável | Padrão |
|---|---|
| APP_HOST | `0.0.0.0`, permite encaminhamento do login para o IP do compute node |
| APP_PORT | `8010` |
| PYTHON_BIN | Python >=3.12 executável no node |
| VENV_DIR | `<projeto>/.venv-<arquitetura>-py<versão>` |
| MONITOR_LOG_DIR | `<projeto>/data/processing` |
| LOG_DIR | `<projeto>/logs` |
| INSTALL_DEPS | `auto`: compara hash do lock e verifica imports |
| WHEELHOUSE | Opcional: diretório de wheels para instalação sem Internet |

INSTALL_DEPS=1 força instalação; INSTALL_DEPS=0 verifica somente os imports.
O código é carregado de src por PYTHONPATH, dispensando build do pacote no compute node.

### Sem Internet no compute node

Prepare a venv em um node da mesma arquitetura/Python com conectividade, ou forneça wheels:

```bash
# Em ambiente com MESMA arquitetura e Python, com conectividade:
python3 -m pip download --only-binary=:all: --require-hashes \
  -r requirements.lock -d /caminho/wheelhouse

# No compute node:
WHEELHOUSE=/caminho/wheelhouse bash deploy_sdumont.sh --no-pull --port 8010
```

Não use wheels x86_64 em GH200 ARM64. Atualizar Git no login não prepara dependências de outra
arquitetura. Se quiser baixar wheels cross-platform, selecione explicitamente plataforma,
implementação e versão do Python alvo no pip; não use a plataforma do login por engano.

## 3. Consultar e parar

```bash
bash deploy_sdumont.sh --status --port 8010
curl http://127.0.0.1:8010/health
tail -f logs/monitor_$(hostname -s)_8010.out
tail -f logs/monitor_$(hostname -s)_8010.err
bash deploy_sdumont.sh --stop --port 8010
```

PID e logs incluem hostname/porta para distinguir nodes com filesystem compartilhado.
A parada aguarda até 30 segundos, sem SIGKILL.

## 4. Túnel NA SABIDONA

O SSH conecta ao login e encaminha para o **IP do compute node**, não para localhost do login:

```bash
ssh -N -o ExitOnForwardFailure=yes \
  -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
  -L 127.0.0.1:8010:IP_DO_COMPUTE_NODE:8010 \
  USUARIO@login.sdumont2nd.lncc.br
```

Helper opcional (prefere autossh se disponível):

```bash
SSH_LOGIN=USUARIO@login.sdumont2nd.lncc.br \
SDUMONT_NODE=IP_DO_COMPUTE_NODE \
bash scripts/sabidona/start_tunnel.sh
```

Aceita SSH_IDENTITY para chave SSH. Fica em foreground e não altera chaves, firewall ou
configurações do host. Para persistência, use o supervisor de túneis já adotado na Sabidona.
Atualize SDUMONT_NODE quando mudar de alocação.

### n8n em container

Bind em 127.0.0.1 da Sabidona só aceita clientes locais do host. No container, localhost é o
próprio n8n. Para ele acessar o túnel, use o IP da bridge apropriada. Os fluxos existentes
usam 172.18.0.1; confirme esse endereço na rede Docker atual:

```bash
SSH_LOGIN=USUARIO@login.sdumont2nd.lncc.br \
SDUMONT_NODE=IP_DO_COMPUTE_NODE TUNNEL_BIND=172.18.0.1 \
bash scripts/sabidona/start_tunnel.sh
```

Nesse caso, base URL no n8n: `http://172.18.0.1:8010`. Não envie API key.
A API não tem autenticação: restrinja acesso à rede/túnel sem publicá-la na Internet.
Nenhum serviço monitor é necessário no EasyPanel; n8n/Open WebUI permanecem nele.

## 5. Teste e integração

Pela base URL do túnel, abra `/docs`. POST `/demo/process` recebe chat_id, user_id e message_id.
Consulte `/requests/<request_id>/progress` e `/chats/<chat_id>/events` em outra aba.
Para acessar no seu computador, use também seu túnel local de acesso à Sabidona.

Instale o SDK no ambiente do Orchestrator e use o mesmo caminho absoluto MONITOR_LOG_DIR.
Valide os locks no filesystem real antes de escrever entre nodes. POST /events é alternativa
se API e Orchestrator não compartilharem os arquivos. O novo workflow n8n copia eventos
para a fila PostgreSQL e confirma o cursor após persistir a página inteira.

Scripts validados localmente em Linux; ainda não executados no Santos Dumont.

A opcao `--port 8010` (ou `--port=8010`) tem prioridade sobre APP_PORT.
Sem a opcao, usa APP_PORT ou o padrao 8010. Informe a mesma porta ao iniciar, consultar status e parar.
O script `scripts/sdumont/start_monitor.sh` tambem aceita `--port`.
