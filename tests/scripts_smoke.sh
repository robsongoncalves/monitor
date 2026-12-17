#!/usr/bin/env bash
# Smoke test Linux dos scripts. Execute em container temporario com o repo em /workspace.
set -Eeuo pipefail
export PROJECT_ROOT=/workspace
export VENV_DIR=/tmp/monitor-test-venv
export LOG_DIR=/tmp/monitor-test-logs
export MONITOR_LOG_DIR=/tmp/monitor-test-events
export APP_PORT=8010
export APP_HOST=127.0.0.1
export PYTHON_BIN
PYTHON_BIN="$(command -v python3)"
cd "$PROJECT_ROOT"
for script in deploy_sdumont.sh scripts/sdumont/*.sh scripts/sabidona/*.sh; do
  bash -n "$script"
done
if PYTHON_BIN=/does-not-exist bash scripts/sdumont/start_monitor.sh --install-only; then
  echo 'Interpretador invalido deveria ter sido rejeitado' >&2; exit 1
fi
bash scripts/sdumont/start_monitor.sh --install-only
bash deploy_sdumont.sh --no-pull
trap 'bash deploy_sdumont.sh --stop' EXIT
bash deploy_sdumont.sh --status
python3 - <<'PY'
import json
import urllib.request
base = 'http://127.0.0.1:8010'
schema = json.load(urllib.request.urlopen(base + '/openapi.json'))
assert 'securitySchemes' not in schema['components']
data = dict(chat_id='linux-test', user_id='test-user', message_id='test-message',
            request_id='linux-request', stage='smoke', description='Teste Linux')
req = urllib.request.Request(base + '/events', data=json.dumps(data).encode(),
                             headers={'Content-Type': 'application/json'})
assert urllib.request.urlopen(req).status == 201
assert urllib.request.urlopen(base + '/docs').status == 200
PY
if bash scripts/sdumont/start_monitor.sh; then
  echo 'Porta ocupada deveria ter sido rejeitada' >&2; exit 1
fi
bash deploy_sdumont.sh --no-pull
python3 - <<'PY'
import json
import urllib.request
progress = json.load(urllib.request.urlopen('http://127.0.0.1:8010/requests/linux-request/progress'))
assert progress['state'] == 'running'
PY
pid_file="$LOG_DIR/monitor_$(hostname -s)_8010.pid"
real_pid="$(cat "$pid_file")"
printf '%s\n' "$$" > "$pid_file"
if bash deploy_sdumont.sh --stop; then
  echo 'PID alheio deveria ter sido recusado' >&2; exit 1
fi
kill -0 "$real_pid"
printf '%s\n' "$real_pid" > "$pid_file"
bash deploy_sdumont.sh --stop
trap - EXIT
if bash deploy_sdumont.sh --status; then
  echo 'Monitor deveria estar parado' >&2; exit 1
fi
echo 'Linux smoke passed: Python/venv, deploy, API sem chave, restart, persistencia e parada segura'
