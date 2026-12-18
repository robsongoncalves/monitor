#!/usr/bin/env bash
# Atualiza o repo e inicia/reinicia apenas este monitor no node atual (porta 8010).
# Login: bash deploy_sdumont.sh --update-only
# Compute node: bash deploy_sdumont.sh --no-pull
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/scripts/sdumont/common.sh"
PROJECT_ROOT="${PROJECT_ROOT:-$SCRIPT_DIR}"
mode=deploy
skip_pull=0
while (( $# )); do
  case "$1" in
    --port)
      [[ $# -ge 2 ]] || { echo 'Erro: --port exige um numero.' >&2; exit 1; }
      APP_PORT="$2"; shift ;;
    --port=*) APP_PORT="${1#*=}" ;;
    --no-pull) skip_pull=1 ;;
    --update-only) mode=update ;;
    --stop) mode=stop ;;
    --status) mode=status ;;
    -h|--help)
      echo 'Uso: deploy_sdumont.sh [--update-only|--no-pull|--stop|--status] [--port 8010]'
      echo 'No login: --update-only. No node alocado: --no-pull.'
      echo 'PYTHON_BIN seleciona o Python; APP_PORT=8010 e APP_HOST=0.0.0.0 por padrao.'
      exit 0 ;;
    *) echo "Argumento desconhecido: $1" >&2; exit 1 ;;
  esac
  shift
done
configure_paths
configure_process_files
cd "$PROJECT_ROOT"

stop_monitor() {
  if [[ ! -f "$PID_FILE" ]]; then return 0; fi
  local pid
  pid="$(cat "$PID_FILE")"
  if is_monitor_process "$pid"; then
    echo "Encerrando monitor PID $pid no node $(hostname -s)..."
    kill -TERM "$pid"
    for _ in {1..30}; do
      if ! is_monitor_process "$pid"; then break; fi
      sleep 1
    done
    if is_monitor_process "$pid"; then
      echo 'Erro: monitor ainda ativo; nenhum encerramento forcado sera feito.' >&2; return 1
    fi
  elif [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    echo 'Erro: PID pertence a outro processo. Nenhum processo foi encerrado.' >&2; return 1
  fi
  rm -f -- "$PID_FILE"
}

if [[ "$mode" == status ]]; then
  if [[ -f "$PID_FILE" ]] && is_monitor_process "$(cat "$PID_FILE")"; then
    echo "Monitor ativo: PID $(cat "$PID_FILE"), porta $APP_PORT"
    exit 0
  fi
  echo 'Nenhum monitor gerenciado por este script no node/porta atuais.'
  exit 1
fi
if [[ "$mode" == stop ]]; then stop_monitor; exit 0; fi

if [[ "$skip_pull" == 0 ]]; then
  branch="${BRANCH:-main}"
  remote="${REMOTE:-origin}"
  [[ "$(git branch --show-current)" == "$branch" ]] || {
    echo "Erro: selecione a branch $branch antes de atualizar." >&2; exit 1;
  }
  git diff --quiet && git diff --cached --quiet || {
    echo 'Erro: alteracoes locais rastreadas; preserve-as antes de atualizar.' >&2; exit 1;
  }
  git pull --ff-only "$remote" "$branch"
fi
if [[ "$mode" == update ]]; then
  echo 'Codigo atualizado. Execute --no-pull no compute node; nenhum processo foi reiniciado.'
  exit 0
fi

resolve_python
start_script="$PROJECT_ROOT/scripts/sdumont/start_monitor.sh"
# Verifica dependencias antes de parar o processo existente.
bash "$start_script" --install-only
stop_monitor
nohup bash "$start_script" >"$STDOUT_LOG" 2>"$STDERR_LOG" </dev/null &
pid=$!
printf '%s\n' "$pid" > "$PID_FILE"

for _ in {1..30}; do
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "Erro ao iniciar. Confira $STDERR_LOG" >&2
    rm -f -- "$PID_FILE"
    exit 1
  fi
  if is_monitor_process "$pid" && "$PYTHON_BIN" - "$APP_PORT" <<'PY' >/dev/null 2>&1
import sys
import urllib.request
urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/health", timeout=1)
PY
  then
    echo "Monitor ativo no node $(hostname -s), porta $APP_PORT, PID $pid"
    echo "stdout: $STDOUT_LOG"
    echo "stderr: $STDERR_LOG"
    exit 0
  fi
  sleep 1
done
echo "Erro: timeout no healthcheck. Confira $STDERR_LOG e use --status/--stop." >&2
exit 1
