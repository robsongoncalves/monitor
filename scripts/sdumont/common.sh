#!/usr/bin/env bash
# Funcoes de ambiente para os scripts do monitor no Santos Dumont.

configure_paths() {
  PROJECT_ROOT="${PROJECT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
  PROJECT_ROOT="$(cd "$PROJECT_ROOT" && pwd)"
  APP_HOST="${APP_HOST:-0.0.0.0}"
  APP_PORT="${APP_PORT:-8010}"
  LOG_DIR="${LOG_DIR:-$PROJECT_ROOT/logs}"
  export PROJECT_ROOT APP_HOST APP_PORT LOG_DIR
  export MONITOR_LOG_DIR="${MONITOR_LOG_DIR:-$PROJECT_ROOT/data/processing}"
  export MONITOR_LOG_LEVEL="${MONITOR_LOG_LEVEL:-INFO}"
  [[ "$APP_PORT" =~ ^[0-9]+$ ]] && (( APP_PORT > 0 && APP_PORT < 65536 )) || {
    echo "Erro: APP_PORT invalida: $APP_PORT" >&2; return 1;
  }
  mkdir -p "$LOG_DIR" "$MONITOR_LOG_DIR"
}

can_run_python() {
  [[ -n "$1" ]] && "$1" -c 'import sys; assert sys.version_info >= (3,12)' >/dev/null 2>&1
}

resolve_python() {
  local candidate module_name
  if [[ -n "${PYTHON_BIN:-}" ]]; then
    can_run_python "$PYTHON_BIN" || {
      echo "Erro: PYTHON_BIN deve executar Python >=3.12 neste node: $PYTHON_BIN" >&2; return 1;
    }
  else
    for candidate in python3.13 python3.12 python3; do
      if command -v "$candidate" >/dev/null 2>&1 && can_run_python "$candidate"; then
        PYTHON_BIN="$(command -v "$candidate")"; break
      fi
    done
    if [[ -z "${PYTHON_BIN:-}" ]] && command -v module >/dev/null 2>&1; then
      # Mesmo fallback do Orchestrator, mas sem command substitution para preservar
      # as alteracoes de PATH/LD_LIBRARY_PATH feitas pelos modulos no shell atual.
      module unload python3/3.13.11_arm64 >/dev/null 2>&1 || true
      for module_name in python3 python3/3.13.11_arm64; do
        module load "$module_name" >/dev/null 2>&1 || continue
        candidate="$(command -v python3 || true)"
        if can_run_python "$candidate"; then
          PYTHON_BIN="$candidate"; break
        fi
        module unload "$module_name" >/dev/null 2>&1 || true
      done
    fi
  fi
  [[ -n "${PYTHON_BIN:-}" ]] || {
    echo "Erro: nenhum Python >=3.12 executavel neste node. Carregue o modulo correto" >&2
    echo "ou informe PYTHON_BIN=/caminho/python3. Nao reutilize Python de outra arquitetura." >&2
    return 1
  }
  local version architecture
  version="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  architecture="$(uname -m)"
  VENV_DIR="${VENV_DIR:-$PROJECT_ROOT/.venv-${architecture}-py${version}}"
  export PYTHON_BIN VENV_DIR
}

configure_process_files() {
  local node_name
  node_name="$(hostname -s)"
  PID_FILE="$LOG_DIR/monitor_${node_name}_${APP_PORT}.pid"
  STDOUT_LOG="$LOG_DIR/monitor_${node_name}_${APP_PORT}.out"
  STDERR_LOG="$LOG_DIR/monitor_${node_name}_${APP_PORT}.err"
}

is_monitor_process() {
  local pid="$1" args cwd
  [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null || return 1
  args="$(tr '\0' ' ' 2>/dev/null < "/proc/$pid/cmdline")" || return 1
  cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null || true)"
  [[ ( "$args" == *"-m uvicorn monitor.main:app"* ||
       "$args" == *"-m uvicorn monitor_orchestrator.main:app"* ) &&
     "$args " == *"--port $APP_PORT "* && "$cwd" == "$PROJECT_ROOT" ]]
}
