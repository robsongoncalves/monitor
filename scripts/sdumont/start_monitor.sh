#!/usr/bin/env bash
# Prepara Python/venv do node e executa o monitor em foreground (padrao: porta 8010).
# Uso: bash scripts/sdumont/start_monitor.sh [--install-only]
set -Eeuo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

INSTALL_ONLY=0
while (( $# )); do
case "$1" in
  --port)
    [[ $# -ge 2 ]] || { echo 'Erro: --port exige um numero.' >&2; exit 1; }
    APP_PORT="$2"; shift ;;
  --port=*) APP_PORT="${1#*=}" ;;
  --install-only) INSTALL_ONLY=1 ;;
  -h|--help)
    echo 'Uso: start_monitor.sh [--install-only] [--port 8010]'
    echo 'Variaveis: PYTHON_BIN, VENV_DIR, APP_HOST, APP_PORT, MONITOR_LOG_DIR,'
    echo '           INSTALL_DEPS=auto|1|0, WHEELHOUSE=/diretorio/wheels'
    exit 0 ;;
  *) echo "Argumento desconhecido: $1" >&2; exit 1 ;;
esac
shift
done
configure_paths
resolve_python
cd "$PROJECT_ROOT"
echo "Node: $(hostname -s) / $(uname -m)"
echo "Python: $PYTHON_BIN"
echo "Venv: $VENV_DIR"
echo "Eventos: $MONITOR_LOG_DIR"

if [[ -d "$VENV_DIR" ]] && ! can_run_python "$VENV_DIR/bin/python"; then
  echo "Erro: venv existente incompativel/incompleta. Use outro VENV_DIR; ela nao sera apagada." >&2
  exit 1
fi
if [[ ! -d "$VENV_DIR" ]]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

verify_packages() {
  "$VENV_DIR/bin/python" -c 'import fastapi,uvicorn,pydantic,pydantic_core,pydantic_settings,portalocker,structlog' \
    >/dev/null 2>&1
}

fingerprint="$(sha256sum requirements.lock | cut -d ' ' -f 1)"
installed_fingerprint="$(cat "$VENV_DIR/.monitor-requirements" 2>/dev/null || true)"
install_deps="${INSTALL_DEPS:-auto}"
if [[ "$install_deps" != auto && "$install_deps" != 1 && "$install_deps" != 0 ]]; then
  echo 'Erro: INSTALL_DEPS deve ser auto, 1 ou 0.' >&2; exit 1
fi
if [[ "$install_deps" == 1 ]] ||
   { [[ "$install_deps" == auto ]] &&
     { [[ "$fingerprint" != "$installed_fingerprint" ]] || ! verify_packages; }; }; then
  pip_options=()
  if [[ -n "${WHEELHOUSE:-}" ]]; then
    pip_options+=(--no-index --find-links "$WHEELHOUSE")
  fi
  "$VENV_DIR/bin/python" -m pip install "${pip_options[@]}" --require-hashes -r requirements.lock
  "$VENV_DIR/bin/python" -m pip check
  printf '%s\n' "$fingerprint" > "$VENV_DIR/.monitor-requirements"
fi
verify_packages || { echo 'Erro: dependencias ausentes. Use INSTALL_DEPS=1 ou WHEELHOUSE.' >&2; exit 1; }

# A execucao a partir do codigo dispensa instalar hatchling/wheel no compute node.
export PYTHONPATH="$PROJECT_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
"$VENV_DIR/bin/python" -c 'import monitor_orchestrator'
if [[ "$INSTALL_ONLY" == 1 ]]; then
  echo 'Ambiente preparado; nenhum servidor iniciado.'
  exit 0
fi

"$VENV_DIR/bin/python" - "$APP_HOST" "$APP_PORT" <<'PY'
import socket
import sys
with socket.socket() as sock:
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((sys.argv[1], int(sys.argv[2])))
PY
echo "Iniciando monitor em $APP_HOST:$APP_PORT; Swagger: /docs"
exec "$VENV_DIR/bin/python" -m uvicorn monitor_orchestrator.main:app \
  --host "$APP_HOST" --port "$APP_PORT" --workers 1
